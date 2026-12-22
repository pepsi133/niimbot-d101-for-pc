# Measure the print position

Use this test when a print does not sit where you expect it, or when you use a new kind of label.

![A printed ruler label next to a tape measure](images/ruler-label-25x50.jpg)

*The test label on a 25 x 50 mm paper roll, next to a tape measure. The 0 line of the label is at a centimetre mark of the
tape. The camera was directly above the 25 mm line, at the edge of the label. This label was printed with a small script,
so it has a second row of numbers and the mark "#3". The command below prints the same rulers.*

## Print the test label

```
niimbot-d101 print pattern --label 25x50
```

Print it twice after you load a roll, and measure the second label. The first one starts where the paper happened to be.
Write a number on each label, so that you do not mix them up.

## What is on it

- A frame on the outermost dots that the print head reaches.
- A ruler on each side. One tick is 1 mm, a longer one is 5 mm, and the longest one is 10 mm.
- A cross in the middle of the label.
- The "0" marks the end that is printed first.

## Measure

1. Put a ruler directly at the edge of the label.
2. Put the 0 of the ruler on the **10 mm line** of the label. Read the position of the 40 mm line. This is the length scale.
3. Put the 0 of the ruler on the 0 line of the label. Read the 10 mm line again. The missing part is the slow paper start.
4. Look at the long edges. The space between the frame and the edge of the label is out of reach of the print head.
5. If you take a photo, aim the camera at the cross in the middle of the label.

Compare the lines exactly **where the label touches the ruler**. The label is so thin that both are at the same height
there. So a line that looks shifted in the photo is really shifted by that distance, also if the camera was tilted. Do not
compare lines that are far from the contact edge, because there the perspective changes the distances.

## Correct it

| What you see | What to do |
|---|---|
| All lines are shifted by the same distance | `niimbot-d101 config --offset X Y`, in mm. X moves the print away from the "0" end. |
| The print starts in the gap or in the middle of a label, also on the second label | `niimbot-d101 calibrate` |
| Only the first label after a roll change is shifted | Nothing. This is normal. |
| The length scale is wrong | `niimbot-d101 config --roll-scale N`. N is the real length divided by the printed length, for example 1.02 if 100 mm on the print are 102 mm on the ruler. If a scale is already saved, multiply it by N. |
| A strip at the top edge (in reading direction) is out of reach | `niimbot-d101 config --roll-edge MM` |
| The first millimetre is squeezed | Keep 1 mm free at the short ends. |

## Results on one printer

Measured from the photo above. The tilt of the camera was calculated out with the two rulers of the label.
The lines at the contact edge give the same length scale (1.007 against 1.008).

| Measurement | Result |
|---|---|
| 10 mm line, from the 0 line | 9.25 mm |
| 40 mm line, from the 0 line | 39.50 mm |
| 10 mm line to 40 mm line | 30.25 mm, which is about 0.8 % too long |
| Squeezed at the start | about 0.8 mm |
| Lost at the end of the 50 mm label | about 0.5 mm |
| Out of reach at the long edges | about 0.3 mm and 0.7 mm |

## Results for three kinds of rolls

The length scale and the edge depend on the roll. All rolls were measured on the same printer.

| Roll | Length scale | Out of reach at the top edge |
|---|---|---|
| 25 x 50 mm paper | 1.008 | 0.3 mm |
| 14 x 30 mm transparent | 1.008 | 1.0 to 1.4 mm |
| 12.5 x 109 mm cable labels | 1.02 | nothing |

The transparent roll was measured on two labels, printed one after the other directly after the roll was loaded:

| Measurement | First label | Second label |
|---|---|---|
| 5 mm line to 25 mm line, on the tape | 20.15 mm | 20.21 mm |
| Start of the print | about 1 mm before the label | at the edge of the label |
| Out of reach at the top edge | about 1.0 mm | about 1.2 mm |

An earlier print on the same roll had 1.4 mm at the top edge, before the roll was taken out and loaded again. So this strip
also depends on how the roll sits in the printer. The tool keeps 1.4 mm free, so that nothing falls off the lower edge.

On the cable labels, the correction was tested at the contact edge with a tape measure:

| Scale | 65 mm on the print, read on the tape |
|---|---|
| 1 (no correction) | 66.3 mm |
| 1.02 | 64.8 mm |

On the 25 x 50 mm paper roll, the 10 mm line and the 40 mm line are 30.25 mm apart without a correction, and 30.1 mm with
a scale of 1.008.

With the correction on the cable labels, the last line of the ruler pattern is at the end of the label, and the cutout is at 37 mm. Without it,
about 2 mm of the image did not fit on the label.

The Python tool corrects the length if you save a scale for the roll. It then draws the label with fewer rows, so thin lines
and QR codes stay whole. The Linux driver does not correct the length, because it gets finished pages: it would have to
remove rows of dots.
