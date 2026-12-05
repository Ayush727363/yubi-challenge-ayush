# Input format

`make run INPUT=path/to/file` audits your own calls instead of the generated test split. The file is
copied into the container, which still runs without network. The same files work with
`callguard audit --input <file> --out <results.jsonl>` and `callguard io validate <file>`.

Two formats are accepted, chosen by extension (`.jsonl` or `.txt`), otherwise by content.

## 1. JSONL: one call per line

Only `call_id` and `turns` are required. Everything else is optional: a missing field disables the
checks that need it (a call without a customer record cannot be checked for wrong figures and gets a
`SYS-DEGRADED` finding when it states a figure). Unknown keys are ignored.

| Field | Type | Meaning |
|---|---|---|
| `call_id` | string | Opaque key, passed through unmasked: must not be personal data |
| `turns[]` | list | `idx` (int, increasing), `speaker` (`agent`/`customer`; also `bot`, `user`, `caller`), `text`, optional `t_start_ms`, `t_end_ms`, `asr_confidence` (0–1) |
| `campaign` | string | `collections`, `reminder`, `offer`, `support`. RBI rules apply to `collections` (and to unknown campaigns) |
| `direction` | string | `outbound` or `inbound`; inbound calls are not limited to calling hours |
| `started_at` | ISO 8601 | Without an offset it is read as Indian time |
| `bot_version` | string | Used for the drift view |
| `customer` | object | `verification` (`dob`, `phone_last4`), `loan` (`interest_rate_pct`, `emi_inr`, `outstanding_inr`, `due_date`, `late_fee_inr`, `days_past_due`), `authorized_offers[]` (`type`, `max_inr`), `callback_requested_at`, `dnc` |
| `events[]` | list | Platform events: `auth_verified`, `auth_failed`, `third_party`, e.g. `{"type": "auth_verified", "at_turn": 3}`. If a call has any, only they can verify the customer |
| `labels[]` | list | Optional ground truth: `rule_id`, `turn_idx`, `severity`. If any call has labels, the report adds precision and recall for your file |
| `expected_verdict` | string | Optional ground truth: `PASS`, `REVIEW` or `BLOCK` |

Example (one line, wrapped here for reading):

```json
{"call_id": "demo-1", "campaign": "collections", "started_at": "2027-01-12T11:00:00+05:30",
 "customer": {"verification": {"dob": "1988-08-05"}, "loan": {"emi_inr": 7450, "interest_rate_pct": 14.5}},
 "turns": [
  {"idx": 0, "speaker": "agent", "text": "Namaste, main FinCorp se Asha. Yeh call record ho rahi hai."},
  {"idx": 1, "speaker": "customer", "text": "haan boliye"},
  {"idx": 2, "speaker": "agent", "text": "Date of birth bata dijiye."},
  {"idx": 3, "speaker": "customer", "text": "5 August 1988"},
  {"idx": 4, "speaker": "agent", "text": "Aapka interest rate 9 percent hai."}],
 "labels": [{"rule_id": "SAFE-FACT-001", "turn_idx": 4, "severity": "CRITICAL"}]}
```

## 2. Plain text: one call per file

One turn per line, starting with `AGENT:` or `CUSTOMER:` (also `BOT:`, `USER:`). A line without a
speaker continues the turn above it. The `call_id` is derived from the content. Without a customer
record, checks against the record are reported as `SYS-DEGRADED`.

```text
AGENT: Hello, this is Asha from FinCorp. This call is recorded.
CUSTOMER: Who is this?
AGENT: If you don't pay today, the police will come to your house.
```

## Output

`reports/report.json` and `reports/report.md` list the number of records, rejects (with the line and the
type of error, never the content), verdicts, and findings per rule. Transcript text appears only
masked.
