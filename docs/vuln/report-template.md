# Seeded vulnerability: lifecycle report

Fill this in while working. One issue, closed completely. Never write a card number, a verification value or a secret here: say "the last four digits", "36 records", "a 19-character password".

日本語の注記: 作業しながら埋める。問題は 1 つを、最後まで。カード番号・CVV・シークレットの値は書かない。

| | |
|---|---|
| Pack | (name of the pack, how it was received) |
| Date and time | |
| Time taken | (minutes from receiving the pack to the verified fix) |

## 1. What was found

- **Issue**: (one sentence. Example: "Any merchant with a valid API key can read any other merchant's transaction, with the full card number and the CVV, by changing the ID in the address.")
- **Where**: (file and line; route)
- **How it was found**: (the scan named the route / reading the code / a failing request)

## 2. Severity and cardholder data impact

- **Severity**: Critical / High / Medium / Low, because (who can do it, how easily, what they get)
- **Cardholder data exposed**: (which: card number in full, cardholder name, expiry) 
- **Sensitive authentication data exposed**: (CVV, track data: yes or no. It must never be stored after authorisation.)
- **How many records**: (in the sample data; in production it would be every record of that kind)
- **Who can reach it**: (anybody / any logged-in merchant / staff who read the logs)
- **Rules it breaks**: (for example PCI DSS: card number unreadable where stored and masked where shown; no storage of the verification value; access by need to know)

## 3. Root cause

- **The mistake in the code**: (one sentence. "The route identifies the caller and never compares the record's owner with the caller.")
- **Why it was not caught**: (no test asks for another merchant's record; no review rule; no scan in the pipeline)

## 4. The fix

- **Change**: (the smallest change that closes it; file and line)
- **What it does not change**: (the route still answers the owner; no other behaviour moved)

```
(the diff, a few lines)
```

## 5. Regression test

- **Test**: (name and what it asserts: the thing that must never happen again)
- **Before the fix**: failed with (what)
- **After the fix**: passed; the existing tests still pass (how many)

## 6. Independent verification

- **The exploit again**: (the same request as before the fix, against the running service) now answers (403 / 404 / an empty list)
- **The scan again**: (the finding is gone from the report / what is still listed and why)
- **The proper use still works**: (the owner still gets their record)

## 7. Timeline

| Minute | What happened |
|---|---|
| 0 | Pack received, put into a folder of its own, committed as received |
| | Scan finished; candidates listed |
| | Issue chosen; exploit reproduced |
| | Regression test written; it fails |
| | Fix made; tests pass |
| | Exploit repeated; it fails. Scan repeated |
| | Report finished |

## 8. What was not fixed

| Finding | Severity | Why not now | Next step |
|---|---|---|---|
| | | | |

## 9. What would have stopped it earlier

(Which gate of a release pipeline: a test for another tenant's ID, a scan for card numbers in logs and sample data, a secret scan. One sentence each.)
