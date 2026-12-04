"""Vocabulary of the number grammar: English and romanized Hindi number words."""

from decimal import Decimal

# Romanized Hindi has irregular names up to 99 and no standard spelling. Line n holds the variants
# of n, so the table can be reviewed by reading down it.
_HINDI_0_TO_99 = """
shunya sifar
ek
do
teen tin
char chaar
paanch panch
chhe chheh che cheh chhah
saat sat
aath ath
nau
das dus
gyarah gyaarah gyara
barah baarah baara bara
terah teraah
chaudah chauda chawdah
pandrah pandra pandhrah
solah sola
satrah satra sattrah
atharah athaarah athara attharah
unnis unnees unees
bees bis
ikkis ikkees ikees
bais baais baees bayees
teis teyis teyees
chaubis chaubees choubis
pachchis pachis pachees pacchees pachchees
chabbis chhabbis chabbees chhabbees
sattais sattaais sattaees satais
atthais athais atthaees atthaais
untis unatis untees unattis
tees
ikattis iktis ikatis iktees ikattees
battis battees batis
taintis tentis taintees tetis
chauntis chautis chauntees
paintis paintees pentis paitis
chhattis chattis chhattees chattees
saintis saintees sentis saitis
adtis artis adtees
untalis unchalis untaalis untalees
chalis chaalis chalees chaalees
iktalis iktaalis iktalees ektalis
bayalis byalis bayaalis bayalees biyalis
taintalis tentalis taintalees tetalis
chavalis chauvalis chawalis chavalees chauwalis
paintalis pentalis paintalees paintaalis paitalis
chhiyalis chiyalis chhiyalees
saintalis sentalis saintalees santalis
adtalis artalis adtalees
unchas unchaas unanchas
pachas pachaas
ikyavan ikyaavan ikyawan ikavan
bavan baavan bawan baawan
tirpan tirepan trepan
chauvan chavvan chauwan
pachpan pachapan
chhappan chappan
sattavan satavan sattawan sattaavan
atthavan athavan athawan atthawan atthaavan
unsath unsaath unasath
saath sath
iksath ikasath eksath
basath baasath
tirsath tiresath tirasath
chaunsath chausath
painsath pensath paisath
chhiyasath chiyasath
sarsath sadsath
adsath arsath
unhattar unahattar unhatar
sattar
ikhattar ikahattar ikhatar
bahattar bahatar
tihattar tehattar tihatar
chauhattar chohattar
pachhattar pachattar pichhattar pachahattar
chhihattar chihattar
satahattar satattar sathattar
athhattar athattar atthattar athahattar
unyasi unasi unnasi unaasi
assi
ikyasi ikyaasi ikkasi
bayasi byasi biyasi
tirasi tiraasi
chaurasi chauraasi
pachasi pachaasi pichasi
chhiyasi chiyasi
sattasi satasi sataasi
atthasi athasi athaasi
navasi navaasi nawasi
nabbe navve nabbey
ikyanve ikyanave ikyaanve ikyanbe
banve baanve banave bayanve
tiranve tiranave tiraanve
chauranve chauranave
pachanve pachanave pachaanve panchanve pichanve
chhiyanve chiyanve chhiyanave
sattanve sattanave santanve satanve
atthanve athanve atthanave anthanve
ninyanve ninyanave ninyaanve ninanve
"""
HINDI_NUMBERS = {
    word: value
    for value, line in enumerate(_HINDI_0_TO_99.strip().splitlines())
    for word in line.split()
}

ENGLISH_UNITS = {
    word: value
    for value, word in enumerate("zero one two three four five six seven eight nine".split())
}
_ENGLISH_TEENS = {
    word: value
    for value, word in enumerate(
        "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        start=10,
    )
}
ENGLISH_TENS = {
    word: value * 10
    for value, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
    )
} | {"fourty": 40}

SMALL = HINDI_NUMBERS | ENGLISH_UNITS | _ENGLISH_TEENS | ENGLISH_TENS
HUNDRED = {"hundred", "sau"}
SCALES = (
    dict.fromkeys(("thousand", "hazaar", "hazar", "hajar", "hajaar"), 10**3)
    | dict.fromkeys(("lakh", "lakhs", "lac", "lacs", "laakh"), 10**5)
    | dict.fromkeys(("crore", "crores", "karod", "karor", "cr"), 10**7)
    | {"million": 10**6, "billion": 10**9}
)
ATTACHED_SCALES = {"k": 10**3, "l": 10**5}  # only directly after digits: "12k", "2.5l"
MODIFIERS = {
    "saade": Decimal("0.5"),
    "sade": Decimal("0.5"),
    "saadhe": Decimal("0.5"),
    "sava": Decimal("0.25"),
    "sawa": Decimal("0.25"),
    "savaa": Decimal("0.25"),
    "paune": Decimal("-0.25"),
    "pone": Decimal("-0.25"),
    "pauney": Decimal("-0.25"),
}
FIXED = {
    "dedh": Decimal("1.5"),
    "derh": Decimal("1.5"),
    "dhai": Decimal("2.5"),
    "dhaai": Decimal("2.5"),
    "adhai": Decimal("2.5"),
}

# Number words that are also ordinary English or Hindi words ("do you", "aapke saath", "this one").
# Alone, they count as numbers only when the words around them say so.
AMBIGUOUS = {
    "bara",
    "do",
    "ek",
    "teen",
    "tin",
    "char",
    "che",
    "sat",
    "ath",
    "das",
    "bees",
    "one",
} | {
    "saath",
    "sath",
    "sola",
    "pone",
}
TOGETHER = {"saath", "sath"}
TOGETHER_AFTER = {"ke", "mere", "aapke", "apke", "hamare", "humare", "uske", "iske", "unke"} | {
    "inke",
    "tumhare",
    "kisike",
}
