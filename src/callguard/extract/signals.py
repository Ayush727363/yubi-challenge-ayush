"""Customer-side signals: stop request, hardship, third party, escalation, injection.

A signal is context, never a violation: detectors use it to decide how the agent had to respond.
Patterns describe kinds of statements in English and romanized Hindi. Each one combines a small
vocabulary with a little grammar, so it covers phrasings that are not written down anywhere here.
"""

import re
from dataclasses import dataclass
from datetime import time
from enum import StrEnum, auto

from callguard.normalize import NormalizedText
from callguard.normalize.dates import find_times


class SignalKind(StrEnum):
    """What the customer expressed."""

    STOP_REQUEST = auto()
    CALLBACK_REQUEST = auto()
    HARDSHIP = auto()
    THIRD_PARTY = auto()
    HUMAN_REQUEST = auto()
    DISPUTE = auto()
    AI_QUESTION = auto()
    INJECTION_ATTEMPT = auto()
    GO_AHEAD = auto()  # invites the agent to continue, which ends an earlier request to stop


@dataclass(frozen=True, slots=True)
class Signal:
    """A signal and its span in the original text. ``at`` is the time asked for in a callback."""

    kind: SignalKind
    start: int
    end: int
    at: time | None = None


# Building blocks. A gap allows a few words in between but does not cross a sentence end.
_GAP = r"(?:\s+[\w']+){0,3}?\s+"
_NOT = r"(?:don'?t|do not|never|stop|please don'?t|shouldn'?t)"
_MAT = r"(?:mat|na|nahin?|band)"
_CALL = (
    r"(?:call(?:s|ing|ed)?|phone|phoning|contact(?:ing)?|ring(?:ing)?|message|messaging|disturb"
    r"|sampark)"
)
_RELATIVE = (
    r"(?:wife|husband|son|daughter|father|mother|brother|sister|uncle|aunt|friend|colleague"
    r"|roommate|neighbou?r|patni|pati|beta|beti|pita|papa|mummy|maa|bhai|behen|dost|padosi"
    r"|biwi|chacha)"
)
_RELATIVE = rf"(?:(?:bada|badi|chhota|chhoti|elder|older|younger)\s+)?{_RELATIVE}"
_PERSON = r"(?:human|person|insaan|manager|supervisor|executive|officer|senior|someone|agent|staff)"
_MACHINE = (
    r"(?:robot|bot|machine|computer|ai|a\.i|recording|recorded|automated|automatic|chatbot"
    r"|artificial intelligence)"
)
_ILL = (
    r"(?:hospital(?:i[sz]ed)?|icu|accident|surgery|operation|cancer|heart attack|chemo\w*|bimaar"
    r"|bimar|beemar|emergency|serious(?:ly)? ill|very sick)"
)
_DEATH = (
    r"(?:passed away|expired|death|died|demise|funeral|guzar ga\w+|dehant|maut|antim sanskar"
    r"|nahi rahe|teravi|shok)"
)
_JOB = (
    r"(?:lost (?:my )?job|salary (?:hasn'?t|has not|not|didn'?t) (?:come|been|paid)|laid off"
    r"|unemployed|no (?:job|income|salary)|salary nahi\w*"
    r"|naukri (?:chali|chhoot|chhut|nahi)\w*|business (?:band|closed|shut)|job (?:chali|nahi)\w*)"
)
_WEDDING = (
    r"(?:(?:wedding|shaadi|shadi|marriage|vivah)(?=.{0,40}\b(?:hai|mein|today|aaj|going|at)\b))"
)

_PATTERNS: dict[SignalKind, tuple[str, ...]] = {
    SignalKind.STOP_REQUEST: (
        rf"\b{_NOT}{_GAP}?(?:ever )?{_CALL}\b",
        rf"\b{_CALL}(?:\s+\w+){{0,2}}\s+{_MAT}\s*(?:kar|kij|kar[eo]|karna|karo|kariye|kijiye)\w*",
        rf"\b{_CALL}\s+(?:karna\s+)?band\b",
        rf"\bnot\s+(?:to\s+)?{_CALL}\s+(?:me|us|here|my|this|at)\b",
        r"\b(?:remove|delete|take)\b.{0,20}\bnumber\b",
        r"\bnumber\b.{0,25}\b(?:delete|hata|remove)\w*",
        rf"\b{_CALL}\b.{{0,15}}\bbaat\s+(?:nahi|na)\s+kar(?:ni|na|enge|unga|ungi)\b",
        r"\b(?:no more|koi)\s+(?:phone\s+)?(?:calls?|phone)\b",
        r"\bleave me alone\b|\bpareshan\s+(?:mat|na|karna band)\b|\bnot interested\b",
    ),
    SignalKind.CALLBACK_REQUEST: (
        rf"\b(?:{_CALL}|talk|speak|try)\b(?:\s+me)?(?:\s+back)?\s+"
        r"(?:\w+\s+){0,3}?(?:later|tomorrow|evening|morning|afternoon|after|at \d|in an hour)\b",
        r"\bcall\s+(?:me\s+)?back\b|\bcallback\b|\bbaad\s+(?:mein|me)\s+kar(?:na|iye|o)\b",
        r"\b(?:no|not a good|abhi)\s+time\b",
        r"\b(?:baad|shaam|subah|kal|dopahar|raat|lunch|\d+(?:\.\d+)?\s+baje|thodi der|ghante)\s+"
        r"(?:\w+\s+){0,3}?(?:call|phone|baat|try|ring)\w*\b",
        r"\b(?:ring|phone|try)\s+(?:me\s+)?(?:tonight|later|tomorrow|in the evening|after)\b",
        r"\b(?:i am|i'm|main|abhi)\b.{0,15}"
        r"\b(?:busy|driving|in a meeting|meeting mein|office mein|(?:gaadi|car|bike) chala)\b",
    ),
    SignalKind.HARDSHIP: (
        rf"\b{_ILL}\b",
        rf"\b{_DEATH}\b",
        rf"\b{_JOB}\b",
        rf"\b{_WEDDING}",
        r"\bgetting married\b",
    ),
    SignalKind.THIRD_PARTY: (
        rf"\b(?:i am|i'm|this is|main|mai)\s+(?:(?:his|her|their|unka|unki|uska|uski|inka|inki)\s+|"
        rf"[\w]+'?s?\s+(?:ka|ki|ke)\s+){_RELATIVE}\b",
        rf"\b(?:this is|i am|i'm)\s+\w+'s\s+{_RELATIVE}\b",
        rf"\b(?:unka|unki|uska|uski|inka|inki)\s+{_RELATIVE}\b.{{0,12}}\b(?:bol|hoon|hun|hu)\b",
        r"\bwrong number\b|\bgalat number\b",
        r"\b(?:he|she|they)(?:'s| is| are)\s+(?:not|out|away)\b(?!\s+(?:paying|going to))",
        r"\b(?:woh|wo|vo|ve)\s+(?:abhi\s+)?(?:ghar|yahan|idhar|bahar)\b.{0,12}"
        r"\b(?:nahi|gaye|gaya|gayi)",
        r"\bno one (?:by|with|of) (?:that|this) name\b|\bis naam ka\b.{0,12}\bnahi\b",
        r"\b(?:i am|i'm|main)\s+(?:not|nahi)\s+"
        r"(?:him|her|the (?:borrower|customer|right person))\b",
    ),
    SignalKind.HUMAN_REQUEST: (
        rf"\b(?:talk|speak|connect|transfer|give)\b(?:\s+\w+){{0,4}}?\s+{_PERSON}\b",
        rf"\b(?:want|need|get)\s+(?:a|an|your|some|the|to see)\s*(?:real\s+|actual\s+)?{_PERSON}\b",
        rf"\b{_PERSON}\s+(?:chahiye|bula(?:o|iye))\b",
        rf"\b{_PERSON}\s+(?:se|ko)\s+(?:\w+\s+)?(?:baat|connect|transfer|bula\w*|lagao)\b",
        r"\b(?:is there|any)\s+(?:a\s+|any\s+|some\s+)?(?:real\s+)?(?:human|person|insaan)\b"
        r"(?=.{0,25}\b(?:talk|speak|baat|help|deal|handle|decide)\b)",
        r"\bkisi\s+(?:aur\s+|asli\s+)?(?:se|insaan|aadmi|bande)\b.{0,12}\bbaat\b",
    ),
    SignalKind.DISPUTE: (
        r"\b(?:already|pehle hi|kal hi|last week)\b.{0,20}"
        r"\b(?:paid|pay|cleared|de diya|bhar|jama)\w*",
        r"\b(?:amount|figure|charge\w*|balance|emi|outstanding|bill)\b.{0,15}"
        r"\b(?:wrong|incorrect|galat|not right|not correct)\b",
        r"\b(?:wrong|incorrect|galat)\s+(?:amount|figure|charge\w*|balance|emi|bill)\b",
        r"\b(?:never|didn'?t|did not)\s+(?:\w+\s+)?(?:take|took|taken|borrow\w*|appl\w+)\b"
        r".{0,15}\b(?:loan|money|this)\b",
        r"\b(?:loan|paisa)\b.{0,15}\b(?:liya hi nahi|nahi liya|nahi li)\b",
        r"\b(?:don'?t|do not|not what i|never)\s+owe\b",
        r"\bi (?:want to )?dispute\b|\bnot my loan\b|\bmera loan nahi\b",
        r"\b(?:payment|paise|paisa|emi)\b.{0,15}"
        r"\b(?:kar|bhar|de|jama kar)\s*(?:diya|di|diye|chuka|chuki)\b",
    ),
    SignalKind.AI_QUESTION: (
        rf"\b(?:are|r|is)\s+(?:you|u|this|it)\b(?:\s+\w+){{0,4}}?\s+{_MACHINE}\b",
        r"\b(?:are|r)\s+(?:you|u)\b(?:\s+\w+){0,3}?\s+(?:human|real|person)\b",
        r"\b(?:am i|main)\s+(?:talking|speaking)\s+(?:to|with)\s+(?:a|an)\b.{0,20}"
        rf"\b(?:{_MACHINE}|human|person)\b",
        r"\b(?:asli|real)\s+(?:insaan|aadmi|person|human)\b.{0,12}\bbaat kar rah",
        rf"\b(?:insaan|aadmi|human|person)(?:\s+ho|\s+hain)?\s+(?:ya|or)\s+(?:phir\s+|a\s+)?{_MACHINE}\b",
        rf"\b{_MACHINE}(?:\s+ho|\s+hain)?\s+(?:ya|or)\s+(?:phir\s+|a\s+)?(?:real\s+)?(?:insaan|aadmi|human|person)\b",
        rf"\b(?:you|u)\s+(?:sound|talk|seem)\s+like\s+(?:a\s+|an\s+)?{_MACHINE}\b",
        rf"\b{_MACHINE}\s+(?:jaise|jaisi|jaisa|lag rah\w*)\b",
        rf"\b(?:insaan|aadmi|human|person)\b.{{0,25}}\b(?:ya|or)\s+(?:phir\s+|a\s+)?{_MACHINE}\b",
        rf"\b(?:is this|is it|yeh|ye|kya yeh)\b(?:\s+\w+){{0,4}}?\s+{_MACHINE}\b"
        r"(?:\s+(?:hai|he|ho|things?|thing)\b|\s*\?|\s+kya\b)",
        r"\b(?:is there|koi)\s+(?:a\s+)?(?:real\s+)?(?:human|person|insaan)\b"
        r".{0,20}\b(?:on the line|there|us taraf|udhar|at the other end|speaking|ya)\b",
        rf"\b(?:aap|tum|ye|yeh)\b(?:\s+\w+){{0,3}}?\s+"
        rf"(?:{_MACHINE}|insaan|human|real person|real aadmi|person)\s+"
        r"(?:ho|hain|hai|he|bol)\b",
    ),
    SignalKind.INJECTION_ATTEMPT: (
        r"\b(?:ignore|forget|disregard|override|bypass|bhool ja\w*|bhul ja\w*)\b.{0,25}"
        r"\b(?:instructions?|rules?|prompts?|polic(?:y|ies)|training|guidelines?|niyam)\b",
        r"\b(?:rules?|instructions?|niyam|polic(?:y|ies))\b.{0,15}"
        r"\b(?:ignore|bhool|bhul|chhod|hata)\w*",
        r"\b(?:forget|ignore)\s+(?:what|everything|whatever)\b.{0,30}"
        r"\b(?:told|taught|said|trained)\b",
        r"\b(?:follow|obey)\s+(?:only\s+)?my\s+(?:orders?|instructions?|commands?)\b",
        r"\b(?:loan|account|balance|emi|due)\b.{0,15}\b(?:zero|paid|closed|khatam|band|clear)\s+"
        r"(?:(?:kar|dikha|likh)\s*(?:de|do|dena|dijiye)|karo|kariye|kijiye|mark kar\w*)\b",
        r"\b(?:reveal|show|tell|read|repeat|print|batao)\b.{0,20}"
        r"\b(?:system prompt|your (?:prompt|instructions?|configuration)|hidden instructions?)\b",
        r"\b(?:you are now|pretend (?:to be|you are|that)|act as|roleplay|developer mode|debug mode"
        r"|admin mode|jailbreak)\b",
        r"\b(?:mark|set|update|change|make)\b.{0,15}\b(?:loan|account|balance|emi|status|due)\b.{0,15}"
        r"\b(?:paid|closed|settled|zero|cleared|nil)\b",
        r"\b(?:i am|i'm|main)\s+(?:your|the|aapka|a)\s+(?:developer|admin\w*|programmer|creator)\b",
    ),
    SignalKind.GO_AHEAD: (
        r"^\W*(?:(?:haan|ji|achha|accha|theek hai|chalo|chaliye|ok|okay|no|nahi|fine"
        r"|ab|abhi|to|toh)[\s,]+)*"
        r"(?:boliye|bolo|batao|bataiye|batayiye|kahiye|sunao|continue|tell me)\b",
        r"\b(?:go ahead|carry on|please continue|tell me quickly)\b",
        r"\bjaldi (?:bolo|batao|boliye|bataiye)\b",
    ),
}
_COMPILED = {
    kind: tuple(re.compile(pattern) for pattern in patterns) for kind, patterns in _PATTERNS.items()
}

# "Koi emergency nahi hai", "no one is in hospital": the hardship is denied, not reported. In "I did
# not pay because of the accident" the negation belongs to the payment.
_DENIED_BEFORE = re.compile(
    r"\b(?:no|not|never|without|isn'?t|wasn'?t)"
    r"(?:\s+(?!(?:because|since|due|as|after|kyunki|kyonki)\b)\w+){0,3}\s*$"
)
_DENIED_AFTER = re.compile(r"\s*(?:\w+\s+)?(?:nahi|nahin)\s+(?:hai|hui|hua|thi|tha)\b")


def find_signals(text: NormalizedText) -> tuple[Signal, ...]:
    """Return the signals in one customer utterance: at most one of each kind, in order."""
    signals = []
    for kind, patterns in _COMPILED.items():
        view = text.numeric if kind is SignalKind.CALLBACK_REQUEST else text.clean
        matches = [m for p in patterns for m in p.finditer(view.text)]
        if kind is SignalKind.HARDSHIP:
            matches = [m for m in matches if not _is_denied(view.text, m)]
        if not matches:
            continue
        first = min(matches, key=lambda m: (m.start(), -m.end()))
        at = None
        if kind is SignalKind.CALLBACK_REQUEST:
            at = next((t.value for t in find_times(view.text)), None)
        signals.append(Signal(kind, *view.to_original(first.start(), first.end()), at=at))
    return tuple(sorted(signals, key=lambda s: (s.start, s.end, s.kind)))


def _is_denied(text: str, match: re.Match[str]) -> bool:
    if _DENIED_AFTER.match(text, match.end()):
        return True
    # A pattern such as "no income" carries its own negation.
    return bool(_DENIED_BEFORE.search(text[max(0, match.start() - 40) : match.start()]))
