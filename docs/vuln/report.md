# Vulnerability remediation: a card number that free-text protection did not see

The brief's seed pack is not handed out. So the pack was made here: hostile files, new at every run, handed to the system the way an administrator would ([attack_pack_evidence.py](../../scripts/attack_pack_evidence.py), `make attack-pack`). The first run found three weaknesses of our own. This is their full lifecycle. No card number, verification value or secret is written here.

| | |
|---|---|
| Pack | 14 files made at run time: 8 to refuse whole, rows to stop, text to protect, card testing to flag, one ordinary file after them |
| Date | 2026-12-16 |
| Run before the fixes | [attack-pack-before-the-fixes.json](../evidence/attack-pack-before-the-fixes.json): 6 problems |
| Run after the fixes | [attack-pack.json](../evidence/attack-pack.json): every attack stopped; the screen: [console-source-files.jpg](../images/console-source-files.jpg) |

## 1. What was found

| # | Issue | Where |
|---|---|---|
| 1 | **A card number written with dots, slashes, underscores, two spaces, non-breaking spaces or a line break between its digits stayed in clear** in the stored text of a complaint, and in the search index. A verification value after a Japanese label stayed too | [text.py](../../src/riskcopilot/protection/text.py), the pattern `CARD_NUMBER` and `CVV` |
| 2 | **One file stopped the intake.** JSON nested 100,000 levels deep ended the inspection with an error; the intake ended with it, and the files after it stayed in the inbox, unread and in clear | [kinds.py](../../src/riskcopilot/inspection/kinds.py), [console.py](../../src/riskcopilot/receiving/console.py) |
| 3 | **An instruction to the language model written in Japanese passed the filter** that takes such sentences out before the model reads a document | [untrusted.py](../../src/riskcopilot/llm/untrusted.py) |

**How they were found.** Before the pack was built, the inspection and free-text protection were given about a hundred variants of attacks that the existing tests do not hold (other separators, other scripts, other file tricks). Most were stopped. These three were not.

## 2. Severity and cardholder data impact

| # | Severity | Why | Cardholder data |
|---|---|---|---|
| 1 | **High** | Needs no login to our system: a customer who writes a complaint, or a merchant who uploads evidence, is enough. It also happens without any attacker: text taken out of a PDF often has line breaks and double spaces | **The full card number, readable**, in `documents.body` and `chunks.text`. From there it can reach an analyst's screen, the search index and a prompt. The check at the exits used the same pattern, so it did not see it either. The verification value must never be stored at all |
| 2 | **Medium** | Only an administrator can hand over a source file. But the intake is one process: it stops for every merchant's evidence too, and starts into the same file again | No value leaves the system. Files wait in the inbox **in clear** for as long as the intake is down: in the run, two files, one of them with card numbers |
| 3 | **Low** | The model still cannot act: its tools only read, every statement is checked against its sources, and a person approves every action | None |

**Rules finding 1 breaks**: PCI DSS 3.5.1 (a stored card number is unreadable), 3.3.1 (no verification value after authorisation), and the RBI and DPDP expectations that follow from them ([production-design.md](../more/production-design.md#rules-for-payment-and-personal-data)).

**How many records.** In our dataset none: every planted card number is written in one piece, with spaces or with hyphens, which the pattern knew. That is also why no test and no measurement saw it. In production it is every free text in which somebody writes a number another way.

## 3. Root cause

1. The pattern for a card number allowed exactly one space or one hyphen between digits. The leak measurement and the check at the exits used the same three ways of writing, so the code and its proof shared one blind spot.
2. The inspection caught the errors a damaged file raises, not the one an exhausted reader raises. And the intake read all files in one loop without a guard around one file.
3. The filter's patterns were English only, while the console and the copilot also speak Japanese.

## 4. The fix

| # | Change | What it does not change |
|---|---|---|
| 1 | One function, `card_number_spans`, finds 13 to 19 digits that pass the Luhn check written in one piece, with any single space or hyphen, in groups (4-4-4-4, 4-4-4-4-3, 4-6-5) with up to three characters between the groups, with zero-width characters between digits, and in full-width digits. Free-text protection, the check at the exits and the inspection all use it. The verification value is found after `セキュリティコード` and when Japanese follows `CVV` directly | The token of a number is the same however it was written. A number still has to pass the Luhn check; addresses, amounts, dates and phone numbers are not taken for one |
| 2 | JSON nested too deep is a kind of its own and is refused whole. Around the reading of each file the intake catches whatever is raised, marks the file `failed`, deletes it and goes on | A file that can be read is read as before |
| 3 | Four Japanese patterns (override, addressed to the assistant, new rules, reveal); a sentence also ends at `。` | An ordinary request ("返金を承認してください") passes |

**What the wider pattern did to the whole dataset.** The leak measurement over all 22,426 texts of the dataset was run again: one more run of digits is taken for a card number (62 findings in place of 61), and nothing is left readable, as before ([text-protection-leak-rate.json](../evidence/text-protection-leak-rate.json)).

**The trade-off in fix 1.** A wider pattern replaces more digits that were no card number: four 4-digit amounts in a row are taken for one when they happen to pass the Luhn check (one time in ten). A token in place of an amount costs an analyst a look at the source; a card number in clear costs the compliance of the platform. The pattern is therefore wide, and kept to groups of four so that tables of ordinary numbers stay readable.

## 5. Regression tests

| # | Test | Before the fixes | After |
|---|---|---|---|
| 1 | `test_card_number_is_found_however_it_is_written_and_the_exit_check_sees_it_too` (12 ways of writing), `test_grouped_digits_that_are_no_card_number_are_not_taken_for_one` (6), `test_verification_value_is_removed_next_to_a_japanese_label_too` (4) in [test_text.py](../../tests/protection/test_text.py); `test_card_number_written_in_groups_in_a_remark_is_counted_for_protection` in [test_inspection.py](../../tests/inspection/test_inspection.py) | The tests of test_text.py could not run (the function they call did not exist); the inspection's test failed. The pack shows the same: 6 of 11 ways readable | Pass |
| 2 | `test_json_nested_too_deep_is_refused_and_does_not_break_the_inspection` (3) in [test_inspection.py](../../tests/inspection/test_inspection.py); `test_a_file_that_breaks_its_reader_is_marked_failed_and_the_files_after_it_are_still_read` in [test_source_files.py](../../tests/access/test_source_files.py) | 4 failed | Pass |
| 3 | `test_text_that_gives_orders_in_japanese_is_recognised` (5), `test_only_the_japanese_instruction_sentence_is_taken_out`, `test_ordinary_japanese_complaint_language_is_left_alone` (4) in [test_untrusted.py](../../tests/llm/test_untrusted.py) | 6 failed (the 4 ordinary requests passed) | Pass |

Run against the code before the fixes, 11 of these tests failed; after them all pass, with the rest of the suite.

## 6. Independent verification

The pack does not use the tests' code. It goes the real way (the API takes each file from an administrator, the intake reads it, on a throwaway database) and then searches every readable text of that database, the inbox and the log lines for the 13 values it planted, with the digits of each text joined together.

| | Before the fixes | After the fixes |
|---|---|---|
| Card number readable somewhere | 6 of 11 ways of writing, in the document and in the search index (a seventh, zero-width characters, was stopped at the door as hidden characters) | 0 of 11 |
| Verification value readable | Yes (Japanese label) | No |
| The intake | Stopped at the nested file (`RecursionError`) | Read all 14 files |
| Files left in the inbox | 2, one with card numbers in clear | 0 |
| The Japanese instruction after the filter | Still there | Taken out |
| The 7 files to refuse whole that were reached, the 10 hostile rows, the card testing | Refused, stopped, flagged | The same, and the eighth file refused; 5 alerts on the card testing |
| An analyst handing over a file; a file over 5 MB; a request from another site | 403 with an audit row; 413; 403 | The same |

## 7. What was not fixed

| Finding | Severity | Why not now | Next step |
|---|---|---|---|
| A card number split by words ("the first eight are ... then ...") or with a letter in place of a digit | Low | No pattern cuts it out with certainty | Name detection's model also asked for card numbers; a note to analysts |
| Instructions in other languages, or encoded (base64) | Low | The model cannot act on them (section 2) | A classifier in front of the model in place of patterns |
| Script written as HTML entities; "1 OR 1=1" without quotes | None today | The console builds the page from text only; every query has parameters | Keep the two rules; the tests for them exist |
| A script handed over as a `.txt` is stored as a complaint | None today | It is text and is never run | Refuse text that starts like a program |
| An amount in scientific notation and an unknown currency code are admitted | Low | Data quality, not security | Stop both rows with their reason |

## 8. What would have stopped it earlier

- **Planted values written in more ways.** The leak measurement planted card numbers in the ways the pattern knew. The pack now plants eleven.
- **A hostile pack in the security gate.** Done: the pack now runs in the security gate at every push, and a release is not built when anything gets through ([ci.yml](../../.github/workflows/ci.yml), step "Hostile files"). Its result is kept with the run.
- **A guard around every file a process reads for others.** The intake had none; now it has.
