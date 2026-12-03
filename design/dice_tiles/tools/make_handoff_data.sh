#!/bin/sh
# Copyright 2026 Stephen (sspboyd). See LICENSE.md.
#
# Rebuilds handoff/test_values.json and handoff/reference/*.svg from the
# sketch. Needs processing-java (Processing > Tools > Install
# "processing-java").
set -e
root=$(cd "$(dirname "$0")/.." && pwd)
temp=$(mktemp -d)
sketch="$temp/handoff_generator"
mkdir -p "$sketch" "$root/handoff/reference"

sed "s|@OUT@|$root/handoff|" "$root/tools/handoff_generator.pde" \
    > "$sketch/handoff_generator.pde"
cp "$root/design.pde" "$root/render.pde" "$sketch/"
sed -e 's/^void settings()/void sketch_settings()/' \
    -e 's/^void setup()/void sketch_setup()/' \
    -e 's/^void draw()/void sketch_draw()/' \
    -e 's/^void keyPressed()/void sketch_key_pressed()/' \
    -e 's/^void mousePressed()/void sketch_mouse_pressed()/' \
    "$root/dice_tiles.pde" > "$sketch/sketch_tab.pde"

processing-java --sketch="$sketch" --run

# Replace each image's fixed size with a viewBox, so that viewers scale it
# instead of cropping it.
for image in "$root"/handoff/reference/*.svg; do
    perl -pi -e 's/ width="(\d+)" height="(\d+)" xmlns=/ viewBox="0 0 $1 $2" xmlns=/' \
        "$image"
done
rm -r "$temp"
