# FROZEN: Tom's diary

Frozen on 2026-12-13, before the node lane is tuned.
Rule: these files do not change. If the generator changes, regenerate under a new folder and a new date; never overwrite.
`heldout` is not to be read by anyone tuning a lane (cats included); only the final run opens it.
`timeline.json` and `notes_meta.json` are ground truth (answers): never feed them to a lane. A lane gets `diary.jsonl` and the question texts only.

Regenerate: `python3 tom/make_diary.py` (check: `--check`).

## build (seed 1)

- `build/timeline.json` `8b6dd1749faed92990ee02666b64cfdaf8aaaa4d1ccc396480d1db46dad883c8`
- `build/diary.jsonl` `ef63971011fa34ef4fe1df94923425f7557ac518086faceffd4197a2af48b380`
- `build/questions.json` `4f23b4b018ec4df065ab7ed57efc0ecaaed49e31e4f71cbebb87234f1e878d3e`
- `build/notes_meta.json` `2f96374cf06d62f697cd2fb75f5e1b82a54e135aa8fe9088e11399d9bed9c04f`

## heldout (seed 7)

- `heldout/timeline.json` `ab9ed6533ad5f55116101b5201f4655010ad9d25ffa3ada0c3557555b6780e6d`
- `heldout/diary.jsonl` `b90324d5fbbd66d27fb9fc3cddf3e0ebe05b1cdc373da6ff0d4b5faaff5d2e35`
- `heldout/questions.json` `edcca8a51a0b12480ea12eda718561c722c1b70addcdd5c3353d5da2d238c6a0`
- `heldout/notes_meta.json` `22c69598f3d29b0351331966cc2d8dd93091c7064adde9a2330cd8d968bf56d7`
