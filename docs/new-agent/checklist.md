# Checklist for each new agent

One copy per person. The [README](README.md) explains the steps.

## Decide first (operator)

- [ ] Where it runs: its own server, a server shared with someone they trust, or their
      own Mac.
- [ ] The owner's numeric Telegram ID. If they do not have one, they install Telegram
      and message you first.
- [ ] Their timezone, and what they like to be called.
- [ ] A working name for the agent.
- [ ] Whether to set a daily spending limit. The default is none.
- [ ] Which shared services it may use, and whether it may connect to Google.
- [ ] What you will tell them about privacy: whoever runs the server can technically see
      what is on it.

## Build (operator or their agent)

- [ ] Bot created and token saved.
- [ ] BotFather: Group Privacy is off and the bot can join groups.
- [ ] Chat key, memory-search key and backup login made for this agent only.
- [ ] Picture invitation made, if you offer one.
- [ ] `host`, `build` and `check` all finish cleanly.
- [ ] `check` passes again after a reboot.
- [ ] Compared with an agent that already works well: skills that are turned on, shared
      keys, tools, weekly jobs, backup model route and monitoring.
- [ ] Tried through the agent: a web search, a web page in its browser, a voice reply, a
      helper task, and each shared service it was given.
- [ ] Each weekly job has been run once.
- [ ] On a Mac: the owner is there to type their password, FileVault is decided, and
      they have clicked Allow for one Desktop file.

## Hand over

- [ ] In a test group you make, the agent answers without being mentioned. Delete the
      group.
- [ ] The owner has the bot's link and has said hello.
- [ ] The owner made their own group with topics and added the agent. Do not make it for
      them.
- [ ] The agent answered the owner in that group. See it happen before you leave.
- [ ] Be reachable for the first half hour.
- [ ] They finish one real task. The other steps can wait.
- [ ] Within the first week: Google and WhatsApp are each connected, or the owner said
      no.

## A week later

- [ ] They used it without being reminded. If not, ask what got in the way.
- [ ] `check` still passes and the latest backup is recent.
- [ ] Spending looks normal, and is well inside any limit you set.
