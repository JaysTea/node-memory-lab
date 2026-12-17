# The node viewer (view/graph.html)

A single page that draws nodes and links. No libraries, nothing leaves the machine. Made by Fabi so he can SEE a
linking idea; it knows nothing about how links are chosen: that is his code's job.

## How to use
1. Have your code write a file `graph.json` (format below), e.g. into this `view/` folder.
2. Open `graph.html` in the browser and press "Open graph.json" (or drop the file on the page).
   Or serve the folder (`python -m http.server 8765` inside `view/`, then http://127.0.0.1:8765/graph.html):
   then the page loads `./graph.json` by itself and "Reload" re-reads it after each run.

## Format
One picture:

    {"nodes": [{"id": 0, "text": "Got a quote for the 4090...", "kind": "tell"}, ...],
     "links": [{"a": 0, "b": 1, "w": 0.5}, ...]}

- `id`: anything unique (a number is fine). `text`: what to show. `kind` (optional): "tell", "ask" or "chatter", only for colour.
- `a`, `b`: the two node ids. `w`: the link's weight, 0 to 1 (thicker and shorter when stronger).
- Any extra fields you put on a node or a link are shown when you hover it (dates, counts, ...).

Several pictures, to step through time with the slider (one per entry added, or one per night):

    {"snapshots": [{"label": "after entry 1", "nodes": [...], "links": [...]},
                   {"label": "after night 1", "nodes": [...], "links": [...]}]}

A node keeps its place from one snapshot to the next, so you can watch links appear, thicken and fade.
Step with the ◀ ▶ buttons or the left and right arrow keys (Home, End; space plays). A node or a link with
`"new": true` is marked in that snapshot: a white ring on the node, a green line for the link.
Drag empty space to move the picture, scroll to zoom towards the pointer, press 0 or "fit" to see everything. The
layout settles and then rests; "re-settle" lets it move again.
Hover a node to see the weight written on each of its links; tick "weights on links" to write it on all of them
(a link's `"real weight"` field is shown if it has one, else `w`).

`sample.json` is three hand-made entries with one hand-made link, only to show the page works.
