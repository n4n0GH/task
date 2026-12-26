#!/usr/bin/env python

# import modules
import os
import re
import html
import json
import time
import curses
import locale
import argparse
import subprocess
import unicodedata
from collections import Counter
from os import listdir
from os.path import isfile, join, dirname, basename
from datetime import date, timedelta
from sys import stdout
from sys import exit as byebye


#set up terminal help text and argparse
parser = argparse.ArgumentParser(description="""
                                 Task is a todo list application that allows you
                                 to quickly create task lists by typing them
                                 without any additional frizz. Write anything
                                 into the input field and see it added as a new
                                 item on your list.\n
                                 Task understands you. By using a natural suffix
                                 like 'in 3 days' it will automatically create a
                                 timestamp and sort the added task according to
                                 it's due date.\n
                                 Once a task is finished, you can use it's id
                                 and delete it by typing ':d id' where 'id' is
                                 the number displayed with the task.\n
                                 """)
source = parser.add_mutually_exclusive_group()
source.add_argument("path", nargs="?",
                    help="""open a todo.txt file right where it is, the file is
                    created if it doesn't exist yet""",
                    metavar="FILE.txt")
source.add_argument("-f", "--file",
                    help="specify an alternative filename to use as default",
                    metavar="(NAME)")
args = parser.parse_args()


# global variables for reuse
if args.file:                                       # Enables user to select a
    fileName = args.file + ".txt"                   # different file to store
else:                                               # the tasks in
    fileName = "tasks.txt"
appName = "Task"                                    # Name of the application
dirName = "hello-task"                              # Directory name
homeDir = os.path.expanduser("~")                   # Use user's home as base
targetDir = homeDir + "/.local/share/" + dirName    # Determine target directory
targetFile = targetDir + "/" + fileName             # Construct full path
if args.path:                                       # A path from the terminal
    fileName = args.path                            # is opened right where it
    targetFile = os.path.abspath(args.path)         # is, not in targetDir
    if not fileName.endswith(".txt"):
        parser.error("can only open .txt files")
    if not os.path.isdir(dirname(targetFile)):
        parser.error("no such directory: " + dirname(targetFile))
tasks = []                                          # Parsed todo.txt task list
lvl = 4                                             # Foresight (view) level
message = ""                                        # Feedback messages
msgColor = 0                                        # Color of feedback message
openTasks = 0                                       # Used to count open tasks
screen = None                                       # Curses window to draw on
page = []                                           # Lines of the current view
scroll = 0                                          # First visible line of page
margin = 3                                          # Empty columns on the left
history = []                                        # Earlier input, for recall
stamp = None                                        # File state when last read
loaded = ""                                         # Path of file last read
fault = ""                                          # Why a file can't be used
pollRate = 1000                                     # Check file every (ms)
noteSize = 6                                        # Tasks per notification
entryName = "hello-task"                            # Name of our .desktop file

# set up classes for easier color coding. curses only hands out colors once the
# screen is up, so the actual values are filled in by colorSetup()
class color:
    black = 0                   # used when also supplying a background
    red = 0                     # used for urgent or deletion
    green = 0                   # used for additions or confirmations
    yellow = 0                  # used for program questions and semi-urgent
    orange = 0                  # used to highlight projects
    purple = 0                  # used to highlight contexts
    white = 0                   # used when also supplying a background


class style:
    bold = curses.A_BOLD
    underline = curses.A_UNDERLINE
    reverse = curses.A_REVERSE


# hand our colors over to curses, the terminal keeps its own background
def colorSetup():
    if not curses.has_colors():
        return
    curses.use_default_colors()
    palette = [("black", curses.COLOR_BLACK),
               ("red", curses.COLOR_RED),
               ("green", curses.COLOR_GREEN),
               ("yellow", curses.COLOR_YELLOW),
               ("orange", 214),
               ("purple", 128),
               ("white", curses.COLOR_WHITE)]
    for pair, (name, code) in enumerate(palette, 1):
        # terminals with a small palette get the closest basic color instead
        if code >= curses.COLORS:
            code = curses.COLOR_YELLOW if name == "orange" else curses.COLOR_MAGENTA
        curses.init_pair(pair, code, -1)
        setattr(color, name, curses.color_pair(pair))


# returns a list of available task files (todo.txt files only)
def listFiles():
    if not os.path.isdir(targetDir):
        return []
    return [f for f in listdir(targetDir)
            if isfile(join(targetDir, f)) and f.endswith(".txt")]

# creates a strikethrough effect on fonts that support it
def strike(text):
    return "̶".join(text) + "̶"


# today's date as an ISO string (todo.txt date format)
def today():
    return date.today().isoformat()


# true if a token is a todo.txt date (YYYY-MM-DD) that really exists
def isDate(token):
    if re.match(r'^\d{4}-\d{2}-\d{2}$', token) is None:
        return False
    try:
        date.fromisoformat(token)
        return True
    except ValueError:
        return False


# amount of terminal cells a string takes up. east asian wide characters need
# two of them and combining ones (like our strikethrough) none at all
def cells(text):
    count = 0
    for char in text:
        if unicodedata.category(char) in ("Mn", "Me", "Cf"):
            continue
        count += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return count


# the part of a string that fits into a given amount of terminal cells
def clip(text, width):
    used = 0
    for index, char in enumerate(text):
        used += cells(char)
        if used > width:
            return text[:index]
    return text


# break text into lines that fit a given width, at spaces wherever possible
def wrap(text, width):
    width = max(width, 1)
    lines = []
    line = None
    for word in text.split(" "):
        if line is not None and cells(line) + 1 + cells(word) <= width:
            line = line + " " + word
            continue
        if line is not None:
            lines.append(line)
        # words that are longer than a whole line have to be chopped up
        while cells(word) > width:
            piece = clip(word, width) or word[0]
            lines.append(piece)
            word = word[len(piece):]
        line = word
    lines.append(line)
    return lines


# write to the screen, whatever doesn't fit is dropped instead of spilling over
def put(y, x, text, attr=0):
    height, width = screen.getmaxyx()
    try:
        screen.addstr(y, x, clip(text, width - x), attr)
    except curses.error:
        pass


# start a new view by forgetting the lines of the last one
def clearScreen():
    global page
    page = []


# add a line to the current view. lead is the fixed bit in front of the text,
# like a task id. text that is too long for the terminal gets wrapped and
# continues below the column it started in, not at the edge of the screen
def out(text="", lead="", attr=0, done=False, center=False):
    page.append({"text": text, "lead": lead, "attr": attr,
                 "done": done, "center": center})


# update feedback messages
def updateMsg(msgBody, msgType):
    global message
    global msgColor
    hint = [(color.yellow, " [!] "),
            (color.yellow, " [?] "),
            (color.red, " [×] "),
            (color.green, " [+] "),
            (color.green, " [✓] ")]
    msgColor = hint[msgType][0]
    message = hint[msgType][1] + msgBody + " "


# set different mode
def mode(m):
    modes = [(color.white, " NORMAL "),
             (color.yellow, " HELP "),
             (color.red, " DELETION "),
             (color.yellow, " FORESIGHT "),
             (color.yellow, " OPEN FILE "),
             (color.yellow, " NEW FILE "),
             (color.yellow, " EDIT ")]
    return modes[m]


# render the modeline, it always sits right above the input
def modeline(v):
    height, width = screen.getmaxyx()
    actions = [":h Help | :o Open | :d Done | :p Purge | :r Remove",
               "enter Go Back",
               "enter Go Back | id Remove File",
               "enter Go Back | value Set Foresight",
               "enter Go Back | id Open File",
               "enter Go Back | name Create New File",
               "enter Save | empty Go Back"]
    modeColor, label = mode(v)
    left = " " + actions[v] + " "
    right = " #" + str(openTasks) + " ~" + str(lvl) + " "
    # if space is tight the actions have to make room for the message
    room = max(width - len(label) - len(right) - len(message), 0)
    if len(left) > room:
        left = left[:room - 4] + "... " if room >= 4 else ""
    put(height - 2, 0, label, modeColor | style.reverse)
    put(height - 2, len(label), left.ljust(room) + right,
        color.white | style.reverse)
    put(height - 2, len(label) + room + len(right), message,
        msgColor | style.reverse)


# render filename above task list
def fileline():
    height, width = screen.getmaxyx()
    if len(listFiles()) > 1:
        indicator = " [+]"
    else:
        indicator = ""
    padding = width - cells(fileName) - len(indicator)
    put(0, 0, " " + fileName + indicator + " " * (padding - 1),
        color.white | style.reverse)


# render the lines of the current view between fileline and modeline
def body():
    global scroll
    height, width = screen.getmaxyx()
    room = max(height - 4, 0)
    rows = []
    for entry in page:
        if entry["center"]:
            for part in wrap(entry["text"], width - margin * 2):
                rows.append([((width - cells(part)) // 2, part, entry["attr"])])
            continue
        # wrapped text keeps the indentation of the line it belongs to
        indent = margin + cells(entry["lead"])
        for count, part in enumerate(wrap(entry["text"], width - indent - 1)):
            if entry["done"] and part:
                part = strike(part)
            row = [(indent, part, entry["attr"])]
            if count == 0:
                row.append((margin, entry["lead"], 0))
                if entry["done"]:
                    row.append((1, "✓", color.green))
            rows.append(row)
    # empty lines at the very end aren't worth scrolling for
    while rows and all(text == "" for x, text, attr in rows[-1]):
        rows.pop()
    scroll =max(min(scroll, len(rows) - room), 0)
    top = 2
    # a view that has nothing but centered lines sits in the middle of the screen
    if page and all(entry["center"] for entry in page):
        top = top + max((room - len(rows)) // 2, 0)
    for y, row in enumerate(rows[scroll:scroll + room]):
        for x, text, attr in row:
            put(top + y, x, text, attr)
    # let the fileline tell if there's more to see above or below
    if scroll > 0:
        put(0, width - 4, "↑", color.white | style.reverse)
    if scroll + room < len(rows):
        put(0, width - 2, "↓", color.white | style.reverse)


# render the whole screen: fileline on top, the current view in the middle and
# the modeline at the bottom, which leaves the last line for the input
def render(v):
    screen.erase()
    fileline()
    body()
    modeline(v)


# render the input line and place the cursor in it
def inputline(label, text, cursor):
    height, width = screen.getmaxyx()
    room = width - len(label) - 1
    # keep the cursor in sight if the input is longer than the line
    start = 0
    while cells(text[start:cursor]) > room and start < cursor:
        start = start + 1
    try:
        screen.move(height - 1, 0)
        screen.clrtoeol()
        put(height - 1, 0, label + clip(text[start:], room))
        screen.move(height - 1, len(label) + cells(text[start:cursor]))
    except curses.error:
        pass
    screen.refresh()


# await a line of user input at the bottom of the screen. while waiting the view
# is kept fresh, it follows terminal resizes and the task list picks up changes
# other programs made to the file. preset is text that's already in the input
def ask(v, label=" > ", preset=""):
    global scroll
    text = preset
    cursor = len(text)
    recall = len(history)
    # editing happens right below the task list, all other modes bring their own
    # view
    listed = v in (0, 6)
    if not listed:
        scroll = 0
    render(v)
    while True:
        inputline(label, text, cursor)
        try:
            key = screen.get_wch()
        except curses.error:
            # nobody typed anything for a while, time to check on the file
            if fileStamp(targetFile) != stamp:
                if listed:
                    updateMsg("File changed on disk", 0)
                    taskList(targetFile)
                    render(v)
                # other views stay as they are, but the news still gets out
                else:
                    loadTasks(targetFile)
            continue
        if key in ("\n", "\r", curses.KEY_ENTER):
            break
        elif key == curses.KEY_RESIZE:
            render(v)
        # page up and down scroll views that are too long for the screen
        elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
            step = max(screen.getmaxyx()[0] - 5, 1)
            scroll = scroll + step if key == curses.KEY_NPAGE else scroll - step
            scroll = max(scroll, 0)
            render(v)
        # arrow up and down walk through earlier input
        elif key in (curses.KEY_UP, curses.KEY_DOWN):
            recall = recall + 1 if key == curses.KEY_DOWN else recall - 1
            recall = max(min(recall, len(history)), 0)
            text = history[recall] if recall < len(history) else preset
            cursor = len(text)
        elif key == curses.KEY_LEFT:
            cursor = max(cursor - 1, 0)
        elif key == curses.KEY_RIGHT:
            cursor = min(cursor + 1, len(text))
        elif key in (curses.KEY_HOME, "\x01"):
            cursor = 0
        elif key in (curses.KEY_END, "\x05"):
            cursor = len(text)
        elif key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            text = text[:max(cursor - 1, 0)] + text[cursor:]
            cursor = max(cursor - 1, 0)
        elif key == curses.KEY_DC:
            text = text[:cursor] + text[cursor + 1:]
        # ctrl+u, ctrl+k and ctrl+w cut like they do in a shell
        elif key == "\x15":
            text = text[cursor:]
            cursor = 0
        elif key == "\x0b":
            text = text[:cursor]
        elif key == "\x17":
            keep = text[:cursor].rstrip()
            keep = keep[:keep.rfind(" ") + 1]
            text = keep + text[cursor:]
            cursor = len(keep)
        # anything else that isn't a control character is typed text
        elif isinstance(key, str) and key >= " ":
            text = text[:cursor] + key + text[cursor:]
            cursor = cursor + 1
    if text.strip() != "":
        history.append(text)
    return text


# path of the sidecar that stores per-file view settings (foresight level).
# kept separate so the todo.txt file itself stays a pure list of tasks.
def confPath(path):
    return join(dirname(path), "." + basename(path) + ".conf")


# read the foresight level for the current file, defaulting to 4
def loadLvl():
    try:
        with open(confPath(targetFile)) as conf:
            value = int(conf.read().strip())
            return value if value in range(1, 5) else 4
    except BaseException:
        return 4


# persist the foresight level for the current file
def saveLvl(value):
    with open(confPath(targetFile), "w") as conf:
        conf.write(str(value))


# parse a single todo.txt line into a task dict
def lineToTask(line):
    t = {"done": False, "completed": None, "priority": None,
         "created": None, "due": None, "ref": None, "parent": None, "task": ""}
    tokens = line.split(" ")
    i = 0
    # completion marker and optional completion date
    if i < len(tokens) and tokens[i] == "x":
        t["done"] = True
        i += 1
        if i < len(tokens) and isDate(tokens[i]):
            t["completed"] = tokens[i]
            i += 1
    # priority, e.g. (A)
    if i < len(tokens) and re.match(r'^\([A-Z]\)$', tokens[i]):
        t["priority"] = tokens[i][1]
        i += 1
    # creation date
    if i < len(tokens) and isDate(tokens[i]):
        t["created"] = tokens[i]
        i += 1
    # the rest is the description, with the due: tag pulled out as metadata
    description = []
    for token in tokens[i:]:
        if token.startswith("due:") and isDate(token[4:]):
            t["due"] = token[4:]
        else:
            description.append(token)
    t["task"] = " ".join(description)
    return t


# serialize a task dict back into a todo.txt line
def taskToLine(t):
    parts = []
    if t["done"]:
        parts.append("x")
        if t["completed"]:
            parts.append(t["completed"])
    elif t["priority"]:
        parts.append("(" + t["priority"] + ")")
    if t["created"]:
        parts.append(t["created"])
    if t["task"]:
        parts.append(t["task"])
    if t["ref"]:
        parts.append("id:" + t["ref"])
    if t["parent"]:
        parts.append("p:" + t["parent"])
    if t["due"]:
        parts.append("due:" + t["due"])
    return " ".join(parts)


# connect subtasks to their parents. todo.txt has no subtasks of its own, so we
# use the same tags as topydo: a parent has id:1 and all of its subtasks have p:1.
# a tag without a counterpart is just something the user wrote, it stays in the
# description
def linkTasks(parsed):
    def drop(t, word):
        words = t["task"].split(" ")
        words.remove(word)
        t["task"] = " ".join(words)
    owner = {}
    for t in parsed:
        for word in t["task"].split(" "):
            if word.startswith("id:") and len(word) > 3:
                owner.setdefault(word[3:], t)
    for t in parsed:
        for word in t["task"].split(" "):
            ref = word[2:] if word.startswith("p:") else None
            parent = owner.get(ref)
            if parent is None or parent["ref"] not in (None, ref):
                continue
            # tasks can't be their own parent, not even with others in between
            above = parent
            while above is not None and above is not t:
                above = owner.get(above["parent"])
            if above is t:
                continue
            parent["ref"] = ref
            t["parent"] = ref
            drop(t, word)
            break
    for t in parsed:
        if t["ref"]:
            drop(t, "id:" + t["ref"])


# all tasks above a subtask, starting with its parent
def ancestors(t):
    above = []
    while t["parent"]:
        t = next(o for o in tasks if o["ref"] == t["parent"])
        above.append(t)
    return above


# a task followed by all of its subtasks
def family(t):
    members = [t]
    if t["ref"]:
        for o in tasks:
            if o["parent"] == t["ref"]:
                members.extend(family(o))
    return members


# subtasks can't be due later than the task they belong to. pulls in the due dates
# of a task and its subtasks where necessary, returns true if there were any
def capDue(t):
    capped = False
    for member in family(t):
        limit = next((o["due"] for o in ancestors(member) if o["due"]), None)
        if limit and member["due"] and member["due"] > limit:
            member["due"] = limit
            capped = True
    return capped


# mark a single task as done or not done
def setDone(t, done):
    t["done"] = done
    t["completed"] = today() if done else None


# read a todo.txt file into a list of task dicts, ids follow line order
def readTasks(path):
    parsed = []
    with open(path, encoding="utf-8") as todofile:
        for line in todofile:
            line = line.rstrip("\n")
            if line.strip() == "":
                continue
            parsed.append(lineToTask(line))
    for index, t in enumerate(parsed):
        t["id"] = index + 1
    linkTasks(parsed)
    return parsed


# write the in-memory task list back out as todo.txt
def writeTasks(path):
    global stamp
    with open(path, "w", encoding="utf-8") as todofile:
        for t in tasks:
            todofile.write(taskToLine(t) + "\n")
    # remember our own change so it isn't mistaken for somebody else's
    stamp = fileStamp(path)


# state of a file on disk, a different stamp means the file was changed
def fileStamp(path):
    try:
        info = os.stat(path)
        return (info.st_mtime_ns, info.st_size)
    except OSError:
        return None


# sanity check for a file we're about to treat as todo.txt. the format forgives
# almost anything, so this is mostly about not opening (and then rewriting)
# files that clearly are something else. returns what's wrong with the file or
# an empty string if it looks fine
def fileSanity(path):
    if not isfile(path):
        return "Not a regular file"
    if not os.access(path, os.R_OK | os.W_OK):
        return "No permission to read and write"
    try:
        with open(path, encoding="utf-8") as todofile:
            lines = todofile.read().split("\n")
    except (OSError, ValueError):
        return "Not a text file"
    for number, line in enumerate(lines, 1):
        # tabs count as well, todo.txt has no use for them
        if re.search(r'[\x00-\x1f\x7f]', line):
            return "Line " + str(number) + " has control characters"
        # a task starts at the very beginning of its line
        if line.startswith(" ") and line.strip() != "":
            return "Line " + str(number) + " is indented"
    return ""


# work out what happened between two versions of a task list, one line for each
# task. ids shift around when lines are removed, so tasks are told apart by their
# description
def taskChanges(before, after):
    def count(source, done):
        return Counter(t["task"] for t in source if t["done"] == done)
    opened = count(after, False) - count(before, False)
    finished = count(after, True) - count(before, True)
    reopened = opened & (count(before, True) - count(after, True))
    removed = Counter(t["task"] for t in before)
    removed = removed - Counter(t["task"] for t in after)
    changes = [("+ ", opened - reopened),
               ("✓ ", finished),
               ("↺ ", reopened),
               ("× ", removed)]
    return [sign + text for sign, group in changes for text in group.elements()]


# show a native desktop notification. this talks to the notification service of
# the desktop via busctl, which is part of systemd. without it (or a desktop)
# nothing happens, the modeline has the news either way. KDE only keeps it in the
# notification history if our .desktop file is installed, see the README
def notify(title, text):
    try:
        subprocess.Popen(["busctl", "--user", "--", "call",
                          "org.freedesktop.Notifications",
                          "/org/freedesktop/Notifications",
                          "org.freedesktop.Notifications",
                          "Notify", "susssasa{sv}i",
                          appName, "0", "view-task", title,
                          # desktops read the text as markup, the title is plain
                          html.escape(text, quote=False),
                          # no actions, one hint: whose notification this is
                          "0", "1", "desktop-entry", "s", entryName, "-1"],
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except OSError:
        pass


# tell the desktop what somebody else did to the file we have open
def notifyChange(path, before):
    if stamp is None:
        lines = ["File is gone"]
    elif fault:
        lines = [fault]
    else:
        lines = taskChanges(before, tasks) or ["No tasks added or finished"]
    if len(lines) > noteSize:
        hidden = len(lines) - noteSize
        lines = lines[:noteSize] + ["... and " + str(hidden) + " more"]
    notify(basename(path) + " changed on disk", "\n".join(lines))


# read a todo.txt file into memory if it passes the sanity check. if it doesn't
# we keep what we have and remember the fault, so nothing gets written to it
def loadTasks(path):
    global tasks
    global stamp
    global fault
    global loaded
    before = tasks
    known = stamp
    stamp = fileStamp(path)
    # our own changes update the stamp and opening another file isn't news, so
    # what's left is somebody else working on the file
    changed = path == loaded and stamp != known
    loaded = path
    # a file that's gone is just a very thorough way of emptying it
    if stamp is None:
        tasks = []
        fault = ""
    else:
        fault = fileSanity(path)
        if fault == "":
            try:
                tasks = readTasks(path)
            except (OSError, ValueError):
                # changed again while we were reading, the next check sorts it
                # out
                fault = "Unable to read file"
    if changed:
        notifyChange(path, before)


# task ids are only reliable as long as the file is still what's on screen
def inSync():
    if fault == "" and fileStamp(targetFile) == stamp:
        return True
    updateMsg("File changed on disk, try again", 0)
    return False


# one-shot migration of a legacy json file into todo.txt format
def jsonMigrate(jsonPath, txtPath):
    global tasks
    with open(jsonPath) as legacy:
        old = json.load(legacy)
    migrated = []
    for o in old.get("tasks", []):
        t = {"done": str(o.get("done")) == "true", "completed": None,
             "priority": None, "created": None, "due": None,
             "ref": None, "parent": None, "task": str(o.get("task", ""))}
        # the old format stored the due date as a unix timestamp
        if "due" in o:
            try:
                t["due"] = date.fromtimestamp(int(o["due"])).isoformat()
            except BaseException:
                t["due"] = None
        migrated.append(t)
    tasks = migrated
    writeTasks(txtPath)
    # carry the foresight level over into the new sidecar
    try:
        legacyLvl = int(old["settings"][0]["lvl"])
    except BaseException:
        legacyLvl = 4
    saveLvl(legacyLvl if legacyLvl in range(1, 5) else 4)


# check if the task file exists, execute creation if not
def fileCheck(path):
    if isfile(path):
        updateMsg("File loaded", 4)
    else:
        # if no todo.txt exists yet but a legacy json file does, migrate it once.
        # the original json is left in place untouched as a backup. legacy files
        # only ever lived in our own directory, so we don't look anywhere else
        legacy = path[:-4] + ".json" if path.endswith(".txt") else path + ".json"
        if dirname(path) == targetDir and isfile(legacy):
            jsonMigrate(legacy, path)
            updateMsg("Migrated tasks from json", 4)
        else:
            fileCreate(path)


# create an empty todo.txt file and directory
def fileCreate(path):
    if not os.path.exists(dirname(path)):
        os.mkdir(dirname(path), 0o755)
    open(path, "w").close()
    updateMsg("New file storage created", 4)


# split typed text into the description of a task and its due date
def splitDue(n):
    due = None
    # if a natural 'in X days' suffix is present, convert it to a due date and
    # strip it from the description
    dueTime = re.search(r'(in\s+(\d+?)\s+day(s\b|\b))$', n, re.M | re.I)
    if dueTime:
        dueDays = int(re.search(r'(\d+)', dueTime.group(), re.M | re.I).group())
        n = n[:-(len(dueTime.group()) + 1)]
        due = (date.today() + timedelta(days=dueDays)).isoformat()
    # due: tags work as well, but the suffix wins if there's both
    description = []
    for token in n.split(" "):
        if token.startswith("due:") and isDate(token[4:]):
            due = due or token[4:]
        else:
            description.append(token)
    return " ".join(description).strip(), due


# add a new task to the todo.txt file
def addTask(n):
    global tasks
    # read the file once more so that whatever others added in the meantime
    # isn't lost, a faulty file is left alone and reported by the next render
    loadTasks(targetFile)
    if fault:
        return
    description, due = splitDue(n)
    t = {"done": False, "completed": None, "priority": None,
         "created": today(), "due": due, "ref": None, "parent": None,
         "task": description}
    tasks.append(t)
    updateMsg("New task added", 3)
    writeTasks(targetFile)


# look up tasks by their ids. returns the ones that exist and whether that's all
# of them, the user is told if it isn't
def findTasks(tokens):
    found = []
    complete = True
    for token in tokens:
        try:
            check = int(token)
        except ValueError:
            updateMsg("Please use the id of the task", 0)
            complete = False
            continue
        match = next((t for t in tasks if t["id"] == check), None)
        if match is None:
            updateMsg("Unable to find task id " + str(check), 0)
            complete = False
        elif match not in found:
            found.append(match)
    return found, complete


# add a subtask to an existing task. it goes to the end of the file like any other
# task, so the ids of everything else stay the same
def addSubtask(n):
    if not inSync():
        return
    number, _, text = n.partition(" ")
    found, complete = findTasks([number])
    if not complete:
        return
    parent = found[0]
    description, due = splitDue(text.strip())
    if description == "":
        updateMsg("Please describe the subtask", 0)
        return
    if parent["parent"]:
        updateMsg("Subtasks can't have subtasks", 0)
        return
    if not parent["ref"]:
        # any number will do as long as no other tag uses it already
        used = {word for t in tasks for word in taskToLine(t).split(" ")}
        ref = 1
        while "id:" + str(ref) in used or "p:" + str(ref) in used:
            ref = ref + 1
        parent["ref"] = str(ref)
    t = {"done": False, "completed": None, "priority": None,
         "created": today(), "due": due, "ref": None, "parent": parent["ref"],
         "task": description}
    tasks.append(t)
    # there's something left to do now, so the parent can't be done
    if parent["done"]:
        setDone(parent, False)
    if capDue(t):
        updateMsg("Subtask added, due date capped", 3)
    else:
        updateMsg("Subtask added", 3)
    writeTasks(targetFile)


# put a task into the input and replace it with whatever comes back. it stays on
# its line in the file, which is what keeps the id the same
def editTask(n):
    if not inSync():
        return
    try:
        check = int(n)
    except ValueError:
        updateMsg("Please use the id of the task", 0)
        return
    match = next((t for t in tasks if t["id"] == check), None)
    if match is None:
        updateMsg("Unable to find task id " + str(check), 0)
        return
    # the due date is part of the text so it can be changed or removed as well
    preset = match["task"]
    if match["due"]:
        preset = (preset + " due:" + match["due"]).strip()
    before = taskToLine(match)
    text = ask(6, " " + str(check) + " > ", preset).strip()
    description, due = splitDue(text)
    if text == preset.strip() or description == "":
        updateMsg("Task not changed", 0)
        return
    # others might have worked on the file while we were typing. the task could
    # have moved to a different line since, so look for the one we started with
    loadTasks(targetFile)
    if fault:
        return
    match = min((t for t in tasks if taskToLine(t) == before),
                key=lambda t: abs(t["id"] - check), default=None)
    if match is None:
        updateMsg("Task changed on disk, edit not saved", 0)
        return
    match["task"] = description
    match["due"] = due
    if capDue(match):
        updateMsg("Task updated, subtask due date capped", 4)
    else:
        updateMsg("Task updated", 4)
    writeTasks(targetFile)


# remove items from the todo.txt file, subtasks go together with their parent
def removeTask(n):
    global tasks
    if not inSync():
        return
    # if removeTask was called without any parameters, purge all done tasks
    if len(n.split()) == 0:
        targets = [t for t in tasks if t["done"]]
        complete = True
        if not targets:
            updateMsg("No finished tasks to remove", 0)
    # otherwise move through the passed parameters
    else:
        targets, complete = findTasks(n.split())
    gone = set()
    for t in targets:
        if not t["done"]:
            updateMsg("Unable to remove unfinished tasks", 0)
            complete = False
        # we don't let this happen, but other programs might
        elif not all(member["done"] for member in family(t)):
            updateMsg("Unable to remove, has unfinished subtasks", 0)
            complete = False
        else:
            gone.update(member["id"] for member in family(t))
    if not gone:
        return
    tasks = [t for t in tasks if t["id"] not in gone]
    # without any subtasks left there's no need for the tag they refer to
    for t in tasks:
        if len(family(t)) == 1:
            t["ref"] = None
    writeTasks(targetFile)
    if complete:
        updateMsg("Removed task", 2)


# toggle item's done state instead of directly removing it
def doneToggle(n):
    if not inSync():
        return
    targets, complete = findTasks(n.split())
    if not targets:
        return
    # sort out what happens to which task before changing any of them, otherwise
    # a subtask that is done because of its parent would be toggled right back
    finish = [t for t in targets if not t["done"]]
    covered = [member["id"] for t in finish for member in family(t)]
    reopen = [t for t in targets if t["done"] and t["id"] not in covered]
    # finishing a task takes care of its subtasks as well
    for t in finish:
        for member in family(t):
            if not member["done"]:
                setDone(member, True)
        if complete:
            updateMsg("Marked task as done", 4)
    # a task isn't done anymore if one of its subtasks isn't
    for t in reopen:
        for member in [t] + ancestors(t):
            setDone(member, False)
        if complete:
            updateMsg("Marked task as not done", 4)
    writeTasks(targetFile)


# work out the group a due date belongs to: its position in the list, its title,
# the color of the title and the foresight level it takes to see it
def dueGroup(due):
    # if there's no due date, it's the "whenever" group
    if not due:
        return 1, "Unscheduled", color.white, 2
    days = (date.fromisoformat(due) - date.today()).days
    if days < 0:
        return 2, "Overdue", style.bold | color.red, 3
    if days == 0:
        return 3, "Today", color.red, 1
    if days == 1:
        return 4, "Tomorrow", color.yellow, 1
    return days + 4, "In " + str(days) + " days", 0, 4


# a task and its subtasks always stay together, so they share the due date that
# comes first. dates that are hidden at the current foresight level don't count
# if there's one that isn't, and neither do the ones of finished tasks
def familyDue(members):
    pending = [t for t in members if not t["done"]] or members
    dates = sorted(t["due"] for t in pending if t["due"])
    visible = [due for due in dates if dueGroup(due)[3] <= lvl]
    return next(iter(visible or dates), None)


# read todo.txt file into memory and lay it out as sorted groups
def renderTasks(content):
    global lvl
    global openTasks
    group = {}
    loadTasks(content)
    lvl = loadLvl()
    # no point in showing a list we can't trust, say what's wrong instead
    if fault:
        updateMsg(fault, 0)
        moji("broken")
        return
    # let's get things sorted
    for o in tasks:
        # subtasks are taken care of by the task they belong to
        if o["parent"]:
            continue
        members = family(o)
        gkey, gval, gattr, glvl = dueGroup(familyDue(members))
        # create groups dynamically based on the existence of keys
        if gkey not in group:
            group[gkey] = {"due": gval, "attr": gattr, "lvl": glvl, "item": []}
        # add tasks to their group keys
        group[gkey]["item"].extend(members)
    openTasks = len([o for o in tasks if not o["done"]])
    #print something cute if no tasks exist
    if not group:
        moji("empty")
    else:
        printCounter = 0
        # and finally put everything on the screen, sorted by group key
        for gkey, items in sorted(group.items()):
            # print only the group that matches current view level settings
            if items["lvl"] <= lvl:
                printCounter = printCounter + 1
                out(items["due"], attr=items["attr"])
                out()
                for o in items["item"]:
                    idSpacing = (5 - len(str(o["id"]))) * " "
                    indent = "  " * len(ancestors(o))
                    text = str(o["task"])
                    # not everybody in a family is due when the title says so
                    if o["due"] and not o["done"] and dueGroup(o["due"])[0] != gkey:
                        text = text + " (" + dueGroup(o["due"])[1].lower() + ")"
                    out(text, str(o["id"]) + idSpacing + indent, done=o["done"])
                out()
        # remind user if hidden tasks
        if printCounter == 0:
            moji("hidden")


# display todo.txt content as task list
def taskList(path):
    clearScreen()
    renderTasks(path)


# await user input and add or remove tasks
def userInput():
    choice = ask(0).strip()
    if choice in (":help", ":?", ":h"):
        userHelp()
    elif choice in (":exit", ":quit", ":q"):
        byebye()
    elif choice.startswith(":e"):
        editTask(choice[2:].strip())
    elif choice.startswith(":s"):
        addSubtask(choice[2:].strip())
    elif choice.startswith(":d"):
        doneToggle(choice[2:].strip())
    elif choice.startswith(":f"):
        foresight(choice[2:].strip())
    elif choice.startswith(":p"):
        removeTask(choice[2:].strip())
    elif choice.startswith(":o"):
        fileswitcher()
    elif choice.startswith(":n"):
        newfile(choice[2:].strip())
    elif choice.startswith(":r"):
        fileRemover()
    # catch user input error to prevent creation of unneccesary tasks
    elif choice.lower() in ("quit", "exit"):
        updateMsg("Did you want to quit?", 1)
    elif choice == "":
        updateMsg("Not sure what to do", 1)
    else:
        addTask(choice)


# update foresight
def foresight(n):
    global lvl
    try:
        value = int(n)
        if value in range(1, 5):
            lvl = value
            saveLvl(value)
            updateMsg("Foresight set to " + str(value), 4)
        else:
            raise ValueError
    except ValueError:
        clearScreen()
        out("Change amount of tasks to display")
        out()
        out("tasks due today and tomorrow", "1    ")
        out("same as 1 plus unscheduled", "2    ")
        out("same as 2 plus overdue", "3    ")
        out("same as 3 plus tasks due days after", "4    ")
        foresightSelect = ask(3).strip()
        try:
            select = int(foresightSelect)
            foresight(select)
        except ValueError:
            updateMsg("Please select a value between 1-4", 0)


# switch to other files
def fileswitcher():
    global targetFile
    global fileName
    clearScreen()
    out("Open available file")
    out()
    i = 0
    fileList = listFiles()
    for singleFile in fileList:
        i = i + 1
        idSpacing = (5 - len(str(i))) * " "
        out(singleFile, str(i) + idSpacing)
    fileSelect = ask(4).strip()
    if fileSelect == "" or fileSelect.startswith("a"):
        return
    try:
        selection = int(fileSelect) - 1
        if selection not in range(len(fileList)):
            raise ValueError
        fileName = fileList[selection]
        targetFile = targetDir + "/" + fileName
        updateMsg("Opened file", 4)
    except ValueError:
        updateMsg("Please select a valid option", 0)
        fileswitcher()


# routine to delete unused/empty files manually
def fileRemover():
    clearScreen()
    out("Select a file for removal")
    out()
    i = 0
    # the file that's currently open is not up for removal
    deletionList = [f for f in listFiles() if join(targetDir, f) != targetFile]
    for singleFile in deletionList:
        i = i + 1
        idSpacing = (5 - len(str(i))) * " "
        out(singleFile, str(i) + idSpacing)
    deleteFile = ask(2).strip()
    if deleteFile == "":
        updateMsg("No file selected", 0)
        return
    try:
        selection = int(deleteFile.split()[0]) - 1
        if selection not in range(len(deletionList)):
            raise ValueError
    except ValueError:
        updateMsg("Please select a valid option", 0)
        fileRemover()
        return
    deletionPath = targetDir + "/" + deletionList[selection]
    try:
        os.remove(deletionPath)
        # clean up the per-file settings sidecar as well
        if isfile(confPath(deletionPath)):
            os.remove(confPath(deletionPath))
        updateMsg("File deleted", 2)
    except OSError:
        updateMsg("Could not delete file", 0)


# create new file
def newfile(file):
    global targetFile
    global fileName
    global tasks
    global lvl
    if len(file) < 1:
        clearScreen()
        out("Please specify a new filename")
        file = ask(5).strip()
    if len(file) >= 1:
        tasks = []
        lvl = 4
        fileName = file.split(" ")[0] + ".txt"
        targetFile = targetDir + "/" + fileName
        fileCheck(targetFile)
    else:
        updateMsg("Please specify a filename", 0)


# short help print
def userHelp():
    clearScreen()
    out("Available commands are")
    out()
    out("Mark a task id as done, seperate multiple tasks by space",
        ":d (id ...)   ")
    out("Add a subtask to a task, they are done and removed together",
        ":s (id) text  ")
    out("Edit a task, it keeps its id",
        ":e (id)       ")
    out("Permanently remove a task, seperate multiple tasks by space",
        ":p (id ...)   ")
    out("Viewing level of tasks, type :f to see further explanation",
        ":f (1-4)      ")
    out("Open another existing file",
        ":o            ")
    out("Creates a new file or opens existing one if filename exists",
        ":n (name)     ")
    out("Remove a file from disk",
        ":r            ")
    out("View this screen",
        ":help, :?     ")
    out("exit the application",
        ":quit, :exit  ")
    out("Scroll if there's more than fits the screen",
        "pgup, pgdn    ")
    ask(1, " > Press return to go back...")


# cute
def moji(mode):
    kao = ""
    msg = ""
    if mode == "empty":
        kao = "(.❛ ᴗ ❛.) "
        msg = "An empty file is nice, but how about adding some tasks?"
    elif mode == "hidden":
        kao = "(￣ω￣;) "
        msg = "I know you think you\'re done but trust me there\'s more..."
    elif mode == "broken":
        kao = "(⊙_⊙)? "
        msg = "This doesn\'t look like a todo list to me, so I won\'t touch it..."
    else:
        kao = "(╥﹏╥) "
        msg = "You\'ll never get to see me..."
    out(kao + msg, center=True)


# bring up the screen and keep things going until the user leaves
def main(window):
    global screen
    screen = window
    colorSetup()
    screen.timeout(pollRate)
    stdout.write("\x1b]2;" + appName + "\x07")
    stdout.flush()
    fileCheck(targetFile)
    while True:
        taskList(targetFile)
        userInput()


# execute program only if not imported as module
if __name__ == "__main__":
    # a file that fails the sanity check isn't opened in the first place
    if os.path.exists(targetFile) and fileSanity(targetFile) != "":
        byebye(appName.lower() + ": " + fileName + " doesn't look like a "
               + "todo.txt file (" + fileSanity(targetFile) + ")")
    # curses needs the locale to get anything beyond ascii right
    locale.setlocale(locale.LC_ALL, "")
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
