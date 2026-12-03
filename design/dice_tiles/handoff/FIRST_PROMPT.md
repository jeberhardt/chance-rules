# First prompt for a new coding session

How to use it:

1. Put the unzipped `dice_tiles` folder inside the project that will use the
   design, for example at `design/dice_tiles/`.
2. Start Claude Code (or another coding agent) in that project's root.
3. Fill in the parts in [square brackets] below. Write "not decided" where you
   don't know. Then paste everything under the line as your first message.

---

I want to add an existing design system, dice_tiles, to this project. You have
no background on it. Its full specification and reference code are in
[design/dice_tiles/].

About this project: [one or two sentences: what it is and who uses it].
Where dice_tiles will appear: [which screen, page or component].
What it should do there: [still image, animated background, interactive ...].
Language and graphics library: [known choices, or "not decided"].
Screen: [sizes, orientation, pixel scale, and mouse or touch].
If the canvas is resized: [new grid, keep the tiles, never happens ...].
Text or controls on top of the pattern: [what, and how they stay readable].
Controls wanted: [tap to swap, new grid, columns, save: which of these].

This first message is for learning only. Don't write or change any project
files yet. Scratch files in a temporary folder are fine.

1. Read these, in this order:
   - `handoff/README.md`
   - `handoff/SPEC.md`, all of it. This is what you will build from.
   - `design.pde`, then `render.pde`, then `dice_tiles.pde`. They are
     Processing (Java): reference code to understand, not to run or copy
     line by line.
   - `handoff/test_values.json`
   - The SVGs in `handoff/reference/`. Render them to images and look at
     them if you can.
   `handoff/dice_tiles_explainer.pdf` is an illustrated overview, if useful.
   If sources disagree, follow the code, then SPEC.md, and tell me.

2. Look at this project: its language, build, graphics library, how it draws
   and animates, its test setup and its conventions. Check rather than assume.
   If no graphics library has been chosen, don't settle on one yet.
   You may recommend options in step 4.

3. Show me you have understood. Work these out and show your working.
   a. A tile has 3 bands. Which gaps have gold, and how many circles in each?
   b. If OPR were 1.4142, what would N be in gap 1? Why does gap 1 need a
      different N from the others?
   c. Two tiles sit side by side. Which values of turns for the left and right
      tile make band 2 meet across the edge they share, from opposite ends?
      How many bands does each need?
   d. A tile with turns = 1 is about to arrive in the cell at row 2, column 3
      of an otherwise settled grid (both counted from 0). At an elapsed time
      just above 0, where does its band 1 lie, and is it visible?
   e. Tile A is settled. Its cell is clicked, so B arrives, and 300 ms later
      it is clicked again, so C arrives. What is drawn in the cell just after
      the second click, and which of it is a bug?
   f. During a swap, what can be seen through the new tile's gaps? And
      through a settled tile's gaps?
   g. With a canvas 1001 by 611 and 6 columns, what are tile_size, rows and
      both offsets?
   h. A 4-band tile is arriving. What is band 2's angle at an elapsed time of
      400 ms, at 30 and at 120 frames per second?

4. Then tell me:
   - how dice_tiles would fit into this project, and what you'd recommend,
   - anything unclear, missing or contradictory in the package,
   - what in this project could make it hard,
   - the questions you need me to answer before planning.

Rules for the work that follows:
- Match SPEC.md. If it disagrees with the code, follow the code and tell me.
  Section 10 lists intended behaviour: don't fix it.
  Section 11 lists what you are free to choose.
- Don't add features, effects, colours or settings that aren't in the spec or
  asked for.
- Keep the maths separate from the drawing, as `design.pde` and `render.pde`
  do, so the maths can be tested without a screen.
- Work in this order: sizes, one still tile, grid, animation, input. At each
  step, test against `handoff/test_values.json` using its tolerances, and
  compare with the reference SVGs, before going on.
- Don't edit the files in [design/dice_tiles/]. They are the reference.
- Keep the credit. Read `LICENSE.md`. When you build, add "Based on dice_tiles
  by Stephen (sspboyd)" where this project shows its credits (ask me where if
  it's unclear), put it in a comment in the files that implement the design,
  and keep `LICENSE.md`, `NOTICE` and `LICENSES/` with the reference files.
- Report honestly what you tested and what you didn't.

Stop after step 4 and wait for my answers.
