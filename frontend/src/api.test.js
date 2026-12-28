import assert from "node:assert/strict";
import test from "node:test";
import { githubLineUrl } from "./api.js";

test("githubLineUrl encodes path segments with spaces and #", () => {
  assert.equal(
    githubLineUrl("o/r", "dir/my file#1.py", 3, 9),
    "https://github.com/o/r/blob/HEAD/dir/my%20file%231.py#L3-L9"
  );
  assert.equal(
    githubLineUrl("o/r", "/src/main.py", 1, 10),
    "https://github.com/o/r/blob/HEAD/src/main.py#L1-L10"
  );
});
