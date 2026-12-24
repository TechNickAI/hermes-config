# Setting up an agent for someone else

One private spec file per person, one builder, one guided first conversation. The
operator does the parts that need an account or a decision. The builder does the rest.
The new agent teaches its own owner.

## The shape

| Stage        | Who does it     | Done when                                                   |
| ------------ | --------------- | ----------------------------------------------------------- |
| 1. Spec      | Operator        | The person's settings file is filled in                     |
| 2. Host      | Builder         | The host check passes after a reboot                        |
| 3. Agent     | Builder         | The agent answers a real message and knows who it works for |
| 4. Hand-off  | Operator        | The owner is in the room and the agent has said hello there |
| 5. First run | Owner and agent | The owner has finished one real task                        |
| 6. Check-in  | Operator        | A look at day 2 and day 7 found nothing stuck               |

## Doing it

Copy the [checklist](checklist.md) for each person.

1. **Create the bot** with Telegram's @BotFather and save its token to a `0600` file. In
   BotFather, turn Group Privacy off so the bot can read groups. Do not make the main
   group yourself. The owner makes it in the first conversation, and the agent moves in
   on its own.
2. **Make two model keys.** The chat key can have a daily limit. The memory-search key
   can only do embeddings and reranking. They are separate because a router that cannot
   price an embedding call may refuse everything on a key that has a dollar limit.
3. **Make a backup login** that can reach only this agent's folder.
4. **Write the spec**, then run the three commands:

   ```bash
   new_agent.py host person.toml
   new_agent.py build person.toml --overlay /path/to/private/overlay
   new_agent.py check person.toml
   ```

5. **Reboot the server and run `check` again.** Then send the owner the bot's link. The
   agent greets them in the private chat and walks them through making their own group
   with topics. Once they say hello there, it makes that group its main room, and the
   private chat only points to it. Stay until you have seen it answer them there.

```toml
[owner]
name = "Example Owner"
telegram_id = 1001            # a number, not an @handle
timezone = "America/Chicago"
# room = -1001234567890       # leave out for a new owner; put it in before a rebuild

[agent]
slug = "example"              # Linux user, backup folder and web path
name = "Scout"
role = "personal assistant"
bot_token_file = "example.bot-token"
model_key_file = "example.model-key"
search_key_file = "example.search-key"
backup_env_file = "example.backup"

[host]
kind = "linux"                # "mac" for the owner's own Mac, see below
ssh_alias = "example-host"
hostname = "agent.example.com"
slot = 0                      # different for each agent on the same server

[operator]
name = "Example Operator"
telegram_id = 2002
support_group = 0             # optional: id of a Telegram group you share with the owner
support_bots = []             # optional: ids of your own agents that may call on this one there

[services]
shared_env = []               # names of shared keys this agent may use
google = false                # true needs google-client.json in the overlay, see below
whatsapp = true               # the owner links their phone from the chat; false leaves it out
avatar_link = ""
```

### On the owner's own Mac

Use `kind = "mac"` and leave out `hostname`. It needs Apple silicon, and the agent runs
in the owner's own account so that it can help with their files. Do this one together:

1. The owner signs in on the Mac's own screen and stays signed in.
2. In System Settings, General, Sharing, turn on Remote Login for that account only, and
   add your SSH key. If you will help from elsewhere later, set up a private network
   such as Tailscale instead of opening a port on their router.
3. Run the same three commands. `host` asks for the Mac password once. It installs
   Chrome and Apple's command line tools if they are missing, and stops the Mac from
   sleeping.
4. Restart the Mac, let the owner sign in, and run `check` again.
5. Before you leave, have the owner ask about a file on their Desktop. macOS shows a
   question on the Mac's screen that calls the agent "osascript". They click Allow. An
   unanswered question can count as a no, and macOS does not ask again. To change it,
   use System Settings, Privacy & Security, Files & Folders.

The agent's browser is a second Chrome with its own sign-ins, and its window opens on
the Mac's screen. With FileVault on, someone must sign in after a power cut before the
agent is back. The builder refuses to touch a Hermes it did not install.

`build` can be run again. It keeps the agent's memory, `SOUL.md`, `config.yaml` and
sign-ins, and restarts the agent only when a key changed.

### Google

Set `google = true` to let the owner connect Gmail, Calendar and Drive from the chat. It
needs one Google OAuth client, which all your agents share:

1. In Google Cloud, make a project, turn on the Gmail, Calendar, Drive, Docs, Sheets,
   Slides, People and Tasks APIs, and create an OAuth client of type Desktop app.
2. Under Google Auth Platform, Audience, set the publishing status to **In production**.
   In Testing, every sign-in expires after seven days.
3. Save the client file as `google-client.json` in the overlay, mode `0600`.

An app that Google has not reviewed shows a warning, and can be approved by 100 people
in total. That suits a few people you know. Do not offer it to strangers.

The agent runs `google-connect`, which opens Google's page in the shared browser and
waits for the owner. Nobody copies links or codes. Each agent keeps its own sign-in, in
its own folder, and its backups include it. The client file does not give access to
anyone's account, but whoever holds it can show a sign-in page under your app's name.

## Decisions, and why

- **On a server, every agent has its own Linux user**, even when it is alone there. Two
  people can then share a server while their files, browser logins, memory and backups
  stay separate. Hermes profiles under one user do not give that separation, because
  each agent can run shell commands as that user.
- **The operator can still read everything.** Root access makes that true on any hosted
  setup, and on a Mac the operator holds the backups. The agent tells its owner so
  during the first conversation.
- **Each agent has its own model key.** Shared keys hide who spent what, and revoking
  one breaks everybody. A daily limit is optional; one set too low cuts the owner off
  mid-chat.
- **The owner is in charge of their agent.** Its settings, groups and apps are theirs to
  change without asking the operator.
- **No shared provider keys by default.** An agent will use any key it can find, so the
  spec must list each one on purpose.
- **Secrets never go in the spec or in chat.** The spec names a file that holds the
  secret, and the builder reads it.
- **The first conversation is a skill, not a document.** People do not read setup
  guides. The agent asks one question at a time, saves progress, and picks up where it
  stopped.
- **The room is a group, not a private chat.** Each subject gets its own topic, and the
  owner can add people later.
- **Weekly upkeep is part of the build.** The agent checks its own skills, memory and
  database, and failures go to the operator. It is installed when your overlay has a
  `housekeeping/` folder holding `dbmaint.py`, `weekly_db_maintenance.py` and
  `job-prompts.json`, which maps `skill-librarian` and `memory-healthcheck-self` to
  their prompts. `OWNER` in a prompt becomes the owner's name. Without the folder, it is
  skipped.
- **Tapping Start gets an answer.** Hermes ignores Telegram's Start button, so a small
  plugin turns it into a hello.
- **The setup skill is locked.** Agents edit their own skills as they learn, and one
  rewrote this guide during its first conversation.
- **A build is not finished until it survives a reboot and a restore.**

## Shared or separate server

Share a server when the people live together or would be comfortable with one operator
fixing both at once. Use separate servers when either person runs heavy work, or when
one of them may later take over their own hosting. Moving out later means restoring that
one user's backup on a new host.
