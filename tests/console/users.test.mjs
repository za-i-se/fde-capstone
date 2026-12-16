/**
 * The users screen: which roles may still be given to a person.
 *
 * 利用者の画面: その人に、まだ付けられる役割。
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { givable } from "../../src/riskcopilot/console/static/js/users.js";

const ROLES = ["support_agent", "analyst", "approver_l1", "approver_l2", "merchant_user", "administrator", "compliance"];

test("staff are offered the staff roles they do not hold yet, never the merchant role / 社員には、まだ持っていない社員の役割だけを出す", () => {
  const open = givable({ merchant_id: null, roles: ["analyst"] }, ROLES);
  assert.deepEqual(open, ["support_agent", "approver_l1", "approver_l2", "administrator", "compliance"]);
});

test("a person of a merchant is offered the merchant role only / 加盟店の人には、加盟店の役割だけを出す", () => {
  assert.deepEqual(givable({ merchant_id: "M-1", roles: [] }, ROLES), ["merchant_user"]);
  assert.deepEqual(givable({ merchant_id: "M-1", roles: ["merchant_user"] }, ROLES), []);
});
