# FROZEN: Tom's conversation log (v2)

Frozen on 2026-12-13, before any retrieval lane exists.
v2 replaced v1 (the diary in data/build and data/heldout, which stays as it is) after the operator's realism review of 13 Dec 2026, before any retrieval lane existed.

Rule: these files do not change. If the generator changes, regenerate under a new folder and a new date; never overwrite.
`heldout` is not to be read by anyone tuning a lane (cats included); only the final run opens it. There is no view of it.
A lane gets only `ts`, `kind`, `text` of each entry of `log.jsonl`, in order, and the question texts of `questions.json`.
Never fed to a lane: `asks_truth.json`, `log_meta.json`, `timeline.json`, and the `as_of` answers and evidence in `questions.json`.

Regenerate: `python3 tom/make_log.py` (check: `--check`; freeze: `--freeze`).

## build (seed 11)

- `build/timeline.json` `73c36da79f3520af702cc7981c94152628c93fcc9ab47ff732bd246af925ff50`
- `build/log.jsonl` `46cab1287fa55a94406be87a67acbdb03f53734a843a170e2e3d027a5fcb8009`
- `build/asks_truth.json` `a79eb57aa29bf1b06a72f838b2f512a9797a54db3653affd7098b80407584a94`
- `build/questions.json` `81497d6dec8b5a0e9d3eb22b12dd596aab2d4ff9eea7c2f97fa771978767a72b`
- `build/log_meta.json` `ab734b242ee11d9ead00074a5d5713fecd14f8d98ed3b862172bfcbba72c7fed`

## heldout (seed 29)

- `heldout/timeline.json` `46baaeb7b2896811bd268e1900101529f82df57737c98d63a1384f5bf6f7b4f4`
- `heldout/log.jsonl` `12a2d5011b36a8c0596fe912b2174c85f104bb4d71b487cb43e73147715492b9`
- `heldout/asks_truth.json` `b7a2ca495eb1a112507afbf89c3c4ab85d795fb18eea9ed72e95803a6fbb71a6`
- `heldout/questions.json` `e8d4f6048cd4a317664468ff82692a1cc101b99c427569fa626141aa06acb734`
- `heldout/log_meta.json` `fe29710b44bfe1b0147d18e4891ccd4e8e639273efb307987a9d8bc8156fe71a`
