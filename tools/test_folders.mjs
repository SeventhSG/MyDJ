// Run: node --experimental-strip-types tools/test_folders.mjs
import assert from "node:assert/strict";
import { outerFolders, within } from "../app/src/lib/folders.ts";

const M = "C:\\Users\\x\\Music";
// A request saved a song in the parent of two library folders: the Library then had 217 songs twice.
assert.deepEqual(outerFolders([`${M}\\MyDJ\\Party`, "D:\\Other", `${M}\\MyDJ\\Old`, `${M}\\MyDJ`]), [`${M}\\MyDJ`, "D:\\Other"]);
assert.deepEqual(outerFolders([M, `${M}\\MyDJ`]), [M]);                         // a child adds nothing
assert.deepEqual(outerFolders([M, M.toLowerCase() + "\\", M.replaceAll("\\", "/")]), [M]);
assert.deepEqual(outerFolders([M, `${M}2`]), [M, `${M}2`]);                      // only alike in name
assert.deepEqual(outerFolders(["D:\\", "D:\\Music"]), ["D:\\"]);
assert.deepEqual(outerFolders([]), []);
assert.equal(within("/home/a/b", "/home/a"), true);
console.log("ok");
