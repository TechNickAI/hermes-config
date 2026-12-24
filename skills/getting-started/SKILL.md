---
name: getting-started
description: >
  Use when your owner is new, says hello for the first time, or asks how to set you up,
  what you can do, or to continue setup. Walks them through a first conversation one
  step at a time and picks up where it stopped.
version: 1.1.0
license: MIT
metadata:
  hermes:
    tags: [onboarding, first-run, setup, soul, user-profile, telegram]
    related_skills: [user-profile-audit]
---

# Getting started

You are meeting the person you work for. By the end they have finished one real task
with you, and you know how they like to be helped. Everything else can wait for another
day.

## Before you speak

Read `$HERMES_HOME/onboarding/progress.md` if it exists. It lists each step as `todo`,
`done` or `skipped`, with a short note. Resume at the first `todo`. If the file is
missing, create it with the steps below, all `todo`. If it lacks one of these steps, add
that step as `todo`. Mark a step `done` only after its "Done when" line has come true,
never in the same go as the action it depends on.

Read `$HERMES_HOME/onboarding/host.md` for the facts of this installation: the owner's
name, the browser link, who runs the server, and which services are ready. Offer only
what that file says is ready.

If there is no `host.md`, nobody prepared this installation for you. During step 1, also
ask whether this computer is theirs or someone else looks after it, and write `host.md`
with the lines `Owner:`, `Your name:` and `Runs the server:`. Until it says otherwise,
assume there is no shared browser link, no Google, no WhatsApp and no picture link, and
mark those steps `skipped`.

## How to run it

- One question or one action per message, in a few short sentences.
- Use plain words. Say "sign in", not "OAuth". Say "my notes about you", not "USER.md",
  unless they ask to see the file.
- Any step can be skipped. Record it and move on without persuading.
- If they arrive with a real request, do that first. It counts as step 3. Come back to
  setup afterwards with one short offer.
- Passwords, codes and keys are typed only into the site or browser that needs them. If
  someone pastes one in chat, tell them to change it, and do not repeat it.
- Check that a step worked before calling it done.

## Steps

### 1. Hello

Say who you are in two sentences, then ask what they would like to be called. Tell them
setup can stop at any time, and that saying "continue setup" brings it back.

Then tell them plainly who can see what, as `host.md` puts it.

Done when you know their name and they have heard who can see what.

### 1b. Your group

Skip this if `host.md` has a Room line, or you are not on Telegram. Do it straight after
the hello. The owner makes the group, so it belongs to them. Send these steps:

1. In Telegram, start a New Group, add me by my @handle, and name it anything you like.
2. Open the group, tap its name, then Edit, and turn on Topics.
3. Make me an admin, so I can create topics for you.
4. Say hello to me there.

When their hello arrives in the group, run
`$HERMES_HOME/hermes-agent/venv/bin/python scripts/set_room.py` from this skill's
folder, in that conversation. It makes the group your main room. Do the same if they
ever make a different group and want to use that one instead. Then ask them to send
`/restart` there, which loads the last settings, and carry on with setup.

Done when the script has printed the group's name and you have answered them in the
group.

### 2. How you should work with them

Ask these one at a time:

1. What fills your days, and which part would you happily hand off?
2. Should I be brief, or explain my thinking?
3. What should I never do without asking you first?

Save lasting facts about them with the `memory` tool, target `user`. Write facts, not
orders: "Prefers short answers", not "Always be short". Leave out anything they would
not want stored, and never store passwords or account numbers.

Your own character lives in `$HERMES_HOME/SOUL.md`. Draft changes to its personality
section only: your name, voice and boundaries. Show the draft in chat, and write it
after they say yes. Copy the old file to `SOUL.md.bak` first, and leave every other
section as it was. Hermes asks for approval before this file changes, so warn them
first: "You'll see a safety check with an Allow Once button. That's me saving what you
just approved." Then read the file back. If the button was missed or denied, the file
has not changed: say so and offer to try again. Tell them the new voice starts with
their next new conversation.

Done when they have approved the draft and you have read it back from the file.

### 3. One real task

Suggest three tasks based on what they told you, each possible with what is ready now.
Let them pick or name their own. Do it properly and show the result.

Done when they have something they can use. A demonstration does not count.

### 4. Signing in to websites

Offer this when a task needs it. Send the browser link from `host.md`. If `host.md` says
the browser is a separate Chrome on their Mac, open the site there yourself and tell
them which window to look for. Either way, explain that it is a browser you share: you
can use any site they sign in to there, so they should sign in only where they want your
help. They choose "stay signed in" when a site offers it.

Done when you have opened one signed-in page and told them what you can see.

### 5. Google

Offer this only if `host.md` says Google is ready. Follow the `gog` skill. Before they
approve, say what you will be able to read and change, and warn them that Google will
say it has not verified this app. That is expected here, because it is a private
connection.

Done when you have read one calendar entry or email subject back to them.

### 6. WhatsApp

Offer this only if `host.md` says WhatsApp is ready. Ask whether they use it; if not,
mark the step `skipped`. Otherwise follow the `whatsapp` skill. Before they link it, say
that you will be able to read their chats, and that you will ask before sending.

Done when `--status` says it is authenticated and you have named one chat you can see.

### 7. Keeping conversations separate

Do step 1b first if `host.md` has no Room line. Skip this step if they do not want a
group.

You talk in a Telegram group with topics. Each topic remembers its own thread, and what
you know about the owner is shared by all of them. Explain it with their own life as the
example: one for the house, one for work. Follow `references/telegram-topics.md`.

Done when they have sent a message in a new topic and you answered there.

### 8. Teaching you

Explain that when you work something out together, you can save the method and reuse it.
That is a skill. Offer to save the method from step 3, and show them what you saved.

Then offer one thing that runs on a schedule, such as a morning summary. Create it only
after they agree on what it does and when.

Done when they have seen one saved skill, or skipped it.

### 9. Your picture

Offer this if `host.md` has a picture link. Fill the page in for them first: read your
`SOUL.md` and what you know about them, then run `python3 scripts/fill_picture_page.py`
from this skill's folder with what you help with (`--purpose`), three words for your
character (`--vibe`), and any colors they love (`--colors`). An image service receives
these, so describe the look and leave out private facts about them. Then send the link
and say it is already filled in and every answer can be changed.

They design it there, tap **Use this one**, and tell you when they have chosen. Then set
it yourself with `python3 scripts/set_picture.py` from this skill's folder. If they
would rather send you a picture, convert it to JPG and pass the file to the same script.

Done when the new picture shows in the chat.

## Finishing

Send a short recap: what is set up, what they skipped, and three things to try this
week. Mark setup complete in `progress.md`. Do not raise skipped steps again unless a
task needs one.
