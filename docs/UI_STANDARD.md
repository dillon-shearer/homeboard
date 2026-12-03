# UI standard

The baseline every UI change follows. Rules approved by the operator on 2026-12-02. "Phone" is the admin site under /admin. "Board" is the kiosk at / (the slideshow, the TV channel and the Control Panel).

If a UI choice is not covered here, stop and ask the operator, then add the answer to this file in the same ticket (P1).

## Structure

### S1
Phone depth: everything is at most 2 taps from Start. Start > page > one window. A window never opens another window; a yes/no confirm is the only exception.

Where it shows today: app/templates/lists.html (Start > Lists > item window, with the delete confirm as the only window on top). A tap that picks a tab, a day or a collection inside a page chooses content and is not a level (like tabs in S2). Phone pages: Start pass (Edit > screen window; the delete confirm is the only window on top), Photos pass, Calendar pass, Lists pass, Settings pass, Sound pass, About pass.

### S2
Board depth: Control Panel > Settings dialog is the deepest. Same confirm exception. Tabs inside a dialog are not a new level.

Where it shows today: app/templates/display.html (#control-panel > Settings... opens #cp-kiosk; Restart board opens the #cp-confirm yes/no).

### S3
A new feature goes into an existing page or group first. A new Start icon, a new page or a new widget kind needs the operator's OK.

Where it shows today: app/templates/start.html (the fixed Start icons: Photos, Calendar, Lists, Settings, Sound). No phone page adds an icon, page or widget kind beyond these (all pages pass).

### S4
Settings live only on the phone Settings page and the board Settings dialog. Photos, Lists, Calendar and Sound pages hold content, not settings.

Where it shows today: app/templates/settings.html (phone) and #cp-kiosk in app/templates/display.html (board). Spotify sign-in, speaker and playlists sit in the Settings Sound group (app/static/settings_sound.js), not on /admin/sound. A tick that belongs to one item (Photos "Show on the board" per collection, Lists "Open on the TV" per list) is content, not a setting. Speaker Connect on /admin/sound is an action, not a setting. All phone pages pass.

### S5
No typing on the board. Anything that needs a keyboard is phone only.

Where it shows today: app/templates/display.html (the Control Panel and its Settings dialog use only sliders, radio buttons, checkboxes and buttons; no text inputs).

## Length and overflow

### L1
Any picker or settings list of unknown length shows 5 rows, then a "Show all (N)" button that opens it in place, and "Show fewer" to close. Ticked rows sort first, and every ticked row shows even past 5, so they are always in view. A native select is exempt.

Where it shows today: app/static/showall.js (ShowAll.apply, shared by both pages that use it). Every phone list built from an array of unknown length:

| List | File | L1 |
| --- | --- | --- |
| Settings > Sound, playlists on the board (#playlists) | app/static/settings_sound.js | Applied |
| Sound page playlist tiles (#board-playlists) | app/static/sound.js | Applied |
| Sound page queue (#queue) | app/static/sound.js | Exempt, L2 content |
| Photo grid | app/static/admin.js | Exempt, L2 content (has its own Show more paging) |
| Upload progress rows (#upload-list) | app/static/admin.js | Exempt, L2 content (the files just picked) |
| Photo collection tabs (#tabs) | app/static/admin.js | Exempt, L2 tab row |
| Photo window collections (#photo-colls) | app/static/admin.js | Applied |
| List tabs (#tabs) | app/static/lists.js | Exempt, L2 tab row |
| List items (#items) | app/static/lists.js | Exempt, L2 content |
| Calendar year (#year-select) | app/static/calendar.js | Exempt, native select |
| Calendar day events (#day-events) | app/static/calendar.js | Exempt, L2 content |
| TV screen buttons on Start (#tv-stops) | app/static/tv_admin.js | Exempt, L2 segmented buttons |
| Widget size and widget list (#widget-size, #widget-list) | app/static/tv_admin.js | Exempt, native select |
| settings.js, start.js, about.js | | No list built from an array |

### L2
Exempt from L1: content itself (photo grid, list items, calendar events), tab rows and segmented button rows (the open one is always in view).

Where it shows today: app/templates/admin.html (the photo grid shows every photo). Also list items (lists.js), calendar day events (calendar.js) and the Sound queue (sound.js).

### L3
On the board nothing is cut off without a way to reach it: it scrolls under the finger.

Where it shows today: app/static/tv.css (.tv-card ul.sp-pls and ul.sp-queue, the Spotify playlist and queue lists, scroll with overflow-y: auto and touch-action: pan-y, and keep their place across redraws).

### L4
Text never spills out of its box: names are one line ending in "...", titles wrap to 2 lines at most.

Where it shows today: app/static/tv.css (one-line names with text-overflow: ellipsis, like the full-screen Spotify artist, album, "From" and queue rows; .sp-track title clamped to 2 lines), checked with 80-character names by tests/test_tv_spotify_columns.py. Phone: screen buttons on Start, list tabs, photo collection tabs and ticks, Settings playlist ticks and the Sound page artist and playlist tiles are one line with "..."; the Sound page track and calendar event titles stop at 2 lines. List item text is content and wraps in full (L2).

### L5
Photo screen: things in the same row never overlap. Caption wraps to 3 lines, shrinks to a floor, then "...".

Where it shows today: app/static/display.js fitCaption (row free width minus 3vw, 3 lines, shrink to 60% or 3vh, then "..."), checked by tests/test_photo_focus.py at 1024x600 and 1920x1080.

### L6
On the board no box overlaps another box and nothing leaves its box at 1024x600. A box that cannot fit scrolls under the finger (L3) or the layout changes; it never draws over its neighbour. A ticket that adds or moves anything on a board surface runs the layout check with the worst case showing: every optional box visible, the longest list, 8 screens.

Where it shows today: layout_problems in tests/chrome.py (one JS check, also used by scripts/shot.py --control-panel), run at 1024x600 by tests/test_control_panel.py (Photos channel, music playing, 8 screens), tests/test_kiosk_settings_dialog.py (each Settings tab) and tests/test_tv_touchscreen.py (the TV page with each widget kind).

## Touch and controls

### T1
Tap targets: 44px minimum on the phone, 48px on the board.

Where it shows today: app/static/win95.css (44px phone minimum) and app/static/display.css (48px Control Panel controls). Phone pages on a touch screen: every control is 44px or has a 44px touch area (buttons and ticks through their ::after area). Exception: Calendar month grid days are 37px wide at 320px (7 columns), 48px tall.

### T2
Board text floor: 18px (3vh at 600px tall). Checked at 1024x600.

Where it shows today: app/static/tv.css (3vh floors, the Spotify device line included at every size), checked by tests/test_tv_touchscreen.py at 1024x600; every text in every Spotify widget size is checked by tests/test_tv_spotify_columns.py.

### T3
Every tap shows its result at once; the server confirms after. On failure the control goes back and a message shows.

Where it shows today: app/static/player.js (Player.volumeChain shows the new volume at once, then PUTs it; Player.transport shows the next song at once for Next and a queue song tap on the TV Spotify widget and the phone Sound page). A tap whose result the board cannot know yet (Back, Play here, a playlist, Next with no queue song known) shows the tapped button pressed (.down, the sunken look; .w95-btn.down in app/static/win95.css on the Control Panel and the Sound page) and a "Starting..." line until the request answers and a fresh /now reply lands: the Spotify message line on the TV widget, the line under the song on the Control Panel (#cp-now-info, which has no queue, so Next always shows "Starting..."), and the status line under the song on the Sound page. Phone: Start TV buttons, collection "Show on the board", list ticks and pins, every Settings control and the Settings playlist ticks (put back on a failed save) pass. Windows with Save show the result when they close (F1).

### T4
One control per job: on/off = checkbox, pick one = radio buttons, small number = "- value +" stepper with hold to repeat, 0-100 range = slider with - and + beside it.

Where it shows today: #cp-kiosk in app/templates/display.html (checkboxes and radio buttons) and the /admin/sound volume slider with - and + (app/static/sound.js). Hold to repeat on steppers: Player.holdStep in app/static/player.js, used by every Settings stepper and the night and day brightness. Settings Brightness has - and + beside its slider (steps of 5, like the night levels). A native dropdown is allowed for a pick-one list (Settings "Back to Photos after", Calendar "Repeats", the screen window Size and List). The pin button on a list row is a quick toggle for the item window's Pinned tick.

### T5
The same control looks and acts the same everywhere. Shared behaviour lives in one shared file (like app/static/player.js), never copied per page.

Where it shows today: app/static/player.js (volume used by the TV widget, the Control Panel and /admin/sound; the queue rows and edits, Player.queueRows and Player.queueEdit, used by the TV widget and /admin/sound; the instant Spotify taps, Player.transport, used by the TV widget, the Control Panel and /admin/sound); wordTransport in app/static/tv_screen.js builds the Back / Play or Pause / Next word buttons for the 2x2, 2x1 and 1x2 Spotify widgets. app/static/ui.js holds the phone page helpers: Ui.showError (the error toast on Photos, Calendar and Lists), Ui.status (the status bar poll on Start, Photos, Calendar, Lists and Settings) and Ui.every (polls that stop while the page is hidden).

## Saving and feedback

### F1
Settings save as you change them, no Save button. Windows that edit one item (a photo, an event, a list item) use Save and Cancel.

Where it shows today: app/static/settings.js (each change saves at once) and app/templates/lists.html (item window with Save and Cancel). Also the photo, collection, event, list options and screen name windows (Save or OK and Cancel). The screen window saves each widget change at once and closes with Done. All phone pages pass.

### F2
Errors are one plain sentence: "Could not <do it>. Try again." Never a code or a raw server message.

Where it shows today: app/static/settings.js ("Could not restart the board. Try again."). Phone pages no longer show a raw server message or code: Settings, Settings Sound and Start errors, and a failed photo upload ("Could not upload this photo. Try again."). Known upload reasons stay as plain sentences ("This photo is too large").

### F3
Anything that deletes or restarts asks first, in a Windows 95 warning dialog, with the button named for the action.

Where it shows today: app/templates/lists.html (delete dialog with the warning icon and a Delete button; "Clear done" asks with a Clear button). Also delete photo, delete collection, delete event, delete screen, restart board and unlink Spotify. Queue song removal uses Undo instead (Decisions log).

### F4
Loading says "Loading...". Empty says what to do next.

Where it shows today: app/templates/settings.html (#playlists-note "Loading..."). Every phone status bar, the photo grid, the lists, the calendar day, the screen window layout and About show "Loading..." first. Empty lines say what to do next ("Nothing on this day. Tap Add Event to add one.").

### F5
Pages update live with no reload, and never redraw under an open window.

Where it shows today: app/static/lists.js (live updates, held back while an item, name, delete or clear window is open). Also Photos (held while a window or drag is open), Calendar (held while the event window is open), Start (screen list held while a screen window is open) and Settings (a field being typed in is not overwritten). About loads once.

## Look and wording

### K1
Windows 95 only, from app/static/win95.css: no new colours, rounded corners, dark mode or emoji. The photo screen stays a bare photo.

Where it shows today: app/static/win95.css, used by every phone page; app/templates/display.html stays a bare photo. All phone pages pass.

### K2
Plain words, sentence case, ASCII only ("Speaker", not "Bluetooth sink").

Where it shows today: app/templates/settings.html (the "Speaker" group). Settings and Sound say "Sound service not running" when the Pi's sound helper is down.

### K3
Phone pages fit 320px wide with no sideways scroll. Board screens fit 1024x600 with no overflow.

Where it shows today: the board layout check, layout_problems in tests/chrome.py (L6), run at 1024x600 by tests/test_control_panel.py, tests/test_kiosk_settings_dialog.py and tests/test_tv_touchscreen.py. Phone at 320px: phone_overflow in tests/chrome.py (no sideways scroll on the page or inside a window), run with touch on by tests/test_start_screen.py (Start, its screen window, About), tests/test_photo_focus.py (Photos and the photo window), tests/test_calendar_page.py (Calendar, the event and delete windows), tests/test_lists_page.py (Lists and its windows), tests/test_settings_sound.py (Settings) and tests/test_sound_page.py (Sound).

## Process

### P1
If a UI choice is not covered by a rule, the agent stops and asks the operator, and the answer is added to the standard in the same ticket.

Where it shows today: CLAUDE.md and .kanban95/preferences.md point agents here.

### P2
A ticket that changes UI names the rule ids it touched in its summary note.

Where it shows today: not built yet.

## Decisions log

### 2026-12-02
- Tab rows and segmented button rows (List tabs, TV screen buttons) are exempt from L1 under L2.
- Volume: slider 0-100 with - and + of 2 on the board and the phone (replaces steps of 5).
- Date on the photo screen reads "Dec 2, 2026".
- Control Panel: the screen behind goes 60% dark and the panel sits inside a wider gap.
- Night dim: on by default, 10:00 PM to 40%, 8:00 AM to 100%, editable on the phone, on/off on the board.
- Photo collections: a photo can be in several; uploads go to the collection that is open.
- Spotify Shuffle and Repeat are buttons with the pressed look (.on) when on, not checkboxes, so they sit with the transport buttons. Repeat cycles Repeat, Repeat all, Repeat one. The progress bar is a slider; one seek is sent on release. Logic in app/static/player.js (Player.modes).
- Full-screen (2x2) Spotify widget (picked from a choice sheet 2026-12-02): no "Spotify" heading. Left half: cover (28vh, sunken edge) with title, artist, album, "From <playlist>" and the device line beside it; under it the progress slider with a small handle and one "0:42 / 3:45" text, then Back / Play or Pause / Next as word buttons of the same size, then Shuffle and Repeat as picture buttons on their own row (Repeat one adds a small "1"), then the volume row "- slider +" with no percent and a small square speaker button (picture only) at its end. With nothing playing the speaker stays the wide button with words. Right half: Queue and Playlists tabs (a segmented button row, L2), Queue open first, one list at a time; the playing playlist has the navy highlight with white text. Queue rows are one line: small cover, then "Title - Artist". Queue row building lives in app/static/player.js (Player.queueRows).
- Half and quarter Spotify widgets match the 2x2 look: the cover has the same sunken edge on every size; 2x1 and 1x2 use the same Back / Play or Pause / Next word buttons (Play here sits beside them in the same row on 2x1 and 1x2); 1x1 keeps the play or pause picture button on the cover. They keep the "Spotify" heading and have no queue, tabs, volume, Shuffle or Repeat. On these sizes the stale or error line is its own row under everything, not an overlay (while it shows the cover drops to 22vh on 2x1 and 26vh on 1x2, and the 2x1 title to 1 line); with no cover the note picture hides when a button sits on the cover.
- Instant Spotify taps on the TV widget (#185, 2026-12-03): Next with a known queue shows the first queue song on the card at once (title, artist, cover, length, 0:00, playing) and drops it from the queue; a queue song tap shows that song at once. Back, Play here, a playlist tap and Next with no queue song show the button pressed and "Starting..." in the message line (in front of the Removed text when the Undo line is up, Undo still tappable). A failed request puts the card back and shows the usual error line. A /now reply that still has the song from before the tap is held off for about 5 s, like Shuffle and Repeat. Logic in app/static/player.js (Player.transport). The Control Panel and the phone Sound page use the same helper since #186: the Sound page has the queue, so Next and a queue song tap show the song at once; the Control Panel has no queue, so Next shows the pressed button and "Starting..." like Back and Play here. On the 2x2 widget the message line (error, stale, Undo, "Starting...") is its own row under both halves, not an overlay, so it never covers the controls (L6).
- Removing a queue song does not ask first; it shows "Removed <title>." with an Undo button for 5 seconds. This is the operator's agreed exception to F3.
- Reordering a list on the board is done with a drag handle (three lines, 48px square) on each row. A touch that starts on a handle does not swipe, open the Control Panel or scroll the list; dragging near the list's top or bottom edge scrolls it. Queue rows also have an X to remove, and a tap on the cover or text plays that song. Logic in app/static/player.js (Player.queueEdit).
- The phone Sound page (/admin/sound) has the Spotify queue too, in a Queue group between the player and the playlist tiles, with the same controls as the board: a 44px drag handle to reorder, X to remove with Undo, tap a song to play it. It uses Player.queueRows and Player.queueEdit from app/static/player.js and shows every row (L2).
- Control Panel layout (option A, chosen 2026-12-02): Screens is one full-width row of icons on top that scrolls sideways (L3) and marks the channel showing now; under it Sound, Picture and Board sit side by side. Checked by scripts/shot.py --control-panel.
- Phone audit (#167) answers: Lists "Clear done" asks first in a warning window with a Clear button (F3). A native dropdown is fine for a pick-one list; Settings "Back to Photos after", Calendar "Repeats" and the screen window Size and List stay dropdowns (T4). Calendar month grid days may be under 44px wide at 320px (T1). A collection's "Show on the board" and a list's "Open on the TV" belong to that item and stay on Photos and Lists (S4). "Helper not running" reads "Sound service not running" on the phone (K2).
- Board text floor (T2), answered 2026-12-02: every text line on the board is at least 18px (3vh at 600px), including half-size list rows, "+N more", the "when" line under an event, the weather hint and the "as of" line. Exempt as dense grids: the month and week calendar day cells and their event chips, and the 7 weather day cells. The board Settings dialog starts clock, date and caption size at 3; a 2 set on the phone shows as 3 on the board. The boot screen label stays as drawn, since it must match the boot picture when the page takes over.
- Calendar widget lists (L3), answered 2026-12-02: the Today and "Coming up" lists in the calendar widget may cut extra events to "+N more" with no way to reach them on the board; the phone Calendar shows everything. Month and week grid days open a day window on tap.
- Failed saves on the board (T3, F2), answered 2026-12-02: a list tick or a list open/close on the TV that fails shows "Could not save that. Try again." as a yellow line at the bottom of the list card for 3 seconds (the Spotify note look). In the Control Panel a failed brightness save shows "Could not save the brightness. Try again." under the slider, and a failed speaker switch shows "Could not connect the speaker. Try again." (or "disconnect") as the speaker state, up to 2 lines.
- Earlier decisions still in force (project brain rows):
  - #10 Every screen except the slideshow is styled Windows 95 from app/static/win95.css; the kiosk page at / stays a plain photo apart from its Control Panel
  - #25 TV screens are a 2x2 grid of five widget kinds that change content by size; each widget stores its col and row
  - #31 The kiosk screen is an HMTECH 10.1 inch 1024x600 HDMI capacitive touchscreen; size TV page text for 600px tall and test at 1024x600
  - #39 Kiosk Control Panel (swipe down on any channel) owns all touches while open and pauses the slideshow through a guard in schedule()
  - #40 Volume: soundbar remote fixed, Pi level pinned at 100%, Spotify rockers are the only control
