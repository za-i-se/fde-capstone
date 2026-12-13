# Mule Accounts and Beneficiary Risk
Policy ID: POL-018
Version: 1.2
Effective from: 2026-06-01
Owner: Risk Operations
Applies to: Fraud analysts

## What a mule account is
A mule account receives money taken from victims and passes it on. Victims are tricked or their accounts are taken over. Each transfer looks like an ordinary payment from a genuine customer, on the customer's own device.

## How mule accounts are found
- Several unrelated customers send money to the same beneficiary within a few days.
- The customers have no earlier payment to that beneficiary.
- Customers complain that they did not make or did not intend the transfer (POL-017).
The transactions alone often look normal. The link between them is the beneficiary, and the strongest evidence is usually in the complaints.

## Handling
- Transfers to the same beneficiary are consolidated into one case (POL-012).
- The case lists the sending customers, the amounts and the complaints.
- A block on further transfers to the beneficiary is requested under POL-005.
- The receiving bank is informed through the agreed channel.

## Care with shared beneficiaries
Landlords, schools, utilities and popular sellers receive money from many unrelated customers. A beneficiary is treated as a mule account only when the payments are recent, the senders have no history with it and at least one sender disputes the payment.

## Protected data
A beneficiary account number is personal data. It is tokenised like any other account number, and the same account receives the same token in transactions, complaints and documents, so that the link survives masking (POL-008).
