// Run: node --experimental-strip-types tools/test_lists.mjs
import assert from "node:assert/strict";
import { byCell, cleanPlaylists, onceBy } from "../app/src/lib/lists.ts";

assert.deepEqual(onceBy([{ id: 1, n: "a" }, { id: 2 }, { id: 1, n: "b" }], (x) => x.id), [{ id: 1, n: "a" }, { id: 2 }]);

// Saved lists with an id twice, songs twice, a lost parent and two lists inside each other.
const got = cleanPlaylists([
  { id: "a", name: "Party", genre: "", parent: null, songs: ["x", "y", "x"] },
  { id: "a", name: "Copy", genre: "Pop", parent: null, songs: ["z"] },
  { id: "b", parent: "gone", songs: null }, null, 7,
  { id: "c", name: "C", genre: "", parent: "d", songs: [] }, { id: "d", name: "D", genre: "", parent: "c", songs: [] },
  { id: "e", name: "E", genre: "", parent: "a", songs: ["x", 5, ""] },
]);
assert.deepEqual(got.map((p) => p.id), ["a", "a-2", "b", "c", "d", "e"]);
assert.deepEqual(got[0].songs, ["x", "y"]);
assert.deepEqual(got[1].songs, ["z"]);
assert.deepEqual([got[2].name, got[2].genre, got[2].parent, got[2].songs], ["Playlist", "", null, []]);
assert.deepEqual([got[3].parent, got[4].parent], [null, "c"]);       // the circle is open, both can be reached
assert.deepEqual([got[5].parent, got[5].songs], ["a", ["x"]]);
assert.deepEqual(cleanPlaylists(got), got);
assert.deepEqual(cleanPlaylists("junk"), []);

// The genre column: a tag or a guess sorts by its name, no genre is last both ways.
const genres = ["Pop", null, "afrobeats", "House", null, "Azis"];
const sorted = (dir) => [...genres].sort((a, b) => byCell(a, b, dir));
assert.deepEqual(sorted(1), ["afrobeats", "Azis", "House", "Pop", null, null]);
assert.deepEqual(sorted(-1), ["Pop", "House", "Azis", "afrobeats", null, null]);
assert.deepEqual([128, null, 90].sort((a, b) => byCell(a, b, -1)), [128, 90, null]);
console.log("ok");
