# task
Task allows you to quickly create to-do lists by typing them without any additional frizz.

Write anything into the input field and see it added as a new item.

![](task.png?raw=true)

## What this
### is
A simple todo manager that allows you to focus on getting your todo list done instead of working out how to work your todo list. It's your piece of paper on your screen.

In fact, here's a comparison between paper and task:

Feature | Task | Paper
--- | --- | ---
What you write is what you get | Yes | Yes
Automatically converts text to timestamps | Yes | No
Let's you remove tasks easily | Yes | Depends
Works without electricity | No | Yes
Can use darkmode | Yes | No
Uses trees as base resource | No | Yes
Neighbors can find your notes in the trash | No | Yes
Written in Snekspeak | Yes | No
Requires a pen or pencil to use | No | Yes
Can create dynamic groups of items according to due date without running out of paper | Yes | No

### isn't
A planner for categories, tags, or collaborative editing. It's not meant to replace more complex tools, but if you're looking for something that's a little prettier than simple text files, this is for you.

## Features
- Any input is regarded as a new task unless it's a specific command
- Writes tasks into a plain [todo.txt](https://github.com/todotxt/todo.txt) file so you can sync it with other machines or edit it with any other todo.txt tool
- Handles multiple files just fine so you can seperate your task lists
- Doesn't require you to learn weird input syntax, commands or grow additional arms to get your shit done
- Doesn't slow you down when writing new tasks
- Tells you when somebody (or something) else added or finished tasks
- Does one thing and does it well
- Not bloated

## Usage
Task only needs Python and the `curses` module that ships with it. An alias makes it feel at home in your terminal:

```
alias task='python3 /path/to/task.py'
```

Command | What it does
--- | ---
`task` | Opens your default list, stored in `~/.local/share/hello-task`
`task -f work` | Opens (or creates) the list `work` in the same place
`task foo.txt` | Opens `foo.txt` in the current directory, or creates it if it doesn't exist yet

Files are checked before they are opened. If one doesn't look like a todo.txt file (not plain text, indented lines, tabs or other control characters), task refuses to touch it.

### Subtasks
`:s 3 Book a hotel in 2 days` adds a subtask to the task with the id 3. Subtasks are listed right below the task they belong to.

- Finishing a task finishes all of its subtasks, and removing it removes them as well
- Reopening a subtask, or adding one to a finished task, reopens the task it belongs to
- A subtask can't be due later than its task. If it is, its due date is moved to the one of the task
- A task and its subtasks are listed under whichever of their due dates comes first, and that's also the one foresight (`:f`) looks at

In the file a task with subtasks is tagged with `id:1` and its subtasks with `p:1`, which is what [topydo](https://github.com/topydo/topydo) does as well.

### Notifications
While a list is open, task sends a desktop notification whenever another program changes the file, so you know what your sync tool or coding agent is up to without looking at the terminal:

Sign | Meaning
--- | ---
`+` | Task was added
`✓` | Task was finished
`↺` | Task was reopened
`×` | Task was removed

Changes you make in that window yourself don't notify you. This needs a Linux desktop with `busctl`, which ships with systemd. Without it everything else works as usual.

KDE only keeps notifications in its history if it knows the application they come from. To have them show up there, install the included desktop entry once (it doesn't add anything to your application menu):

```
install -Dm644 -t ~/.local/share/applications hello-task.desktop
```

## What about
### Org-Mode?
Org-Mode is a very versatile and complex system available for a myriad of interfaces, emacs being the most famous implementation. It's way more than what I needed so I made task.

### that other tool I like?
There are a lot of TUI based todo or task applications out there but none of them are as lean as I wanted them to be. Hell, some are even written in NodeJS and require a metric fuckton of bloat to be installed with the tool just to be able to use it. No thanks.
