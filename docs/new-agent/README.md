# Setting up an agent for someone else

One private spec file per person, one builder, one guided first conversation. The
operator does the parts that need an account or a decision. The builder does the rest.
The new agent teaches its own owner.

## The shape

| Stage       | Who does it     | Done when                                                     |
| ----------- | --------------- | ------------------------------------------------------------- |
| 1. Spec     | Operator        | `validate` passes on the person's spec                        |
| 2. Host     | Builder         | The host check passes after a reboot                          |
| 3. Agent    | Builder         | The agent answers a real message and knows who it works for   |
| 4. Hand-off | Operator        | The owner has one link and one sentence telling them to tap it |
| 5. First run | Owner and agent | The owner has finished one real task                          |
| 6. Check-in | Operator        | A look at day 2 and day 7 found nothing stuck                 |

## Decisions, and why

- **Every agent has its own Linux user**, even when it is alone on a host. Two people can
  then share a server while their files, browser logins, memory and backups stay
  separate. Hermes profiles under one user do not give that separation, because each
  agent can run shell commands as that user.
- **The operator can still read everything.** Root access makes that true on any hosted
  setup. The agent tells its owner so during the first conversation.
- **Each agent has its own model key with a daily limit.** Shared keys hide who spent
  what, and revoking one breaks everybody.
- **No shared provider keys by default.** An agent will use any key it can find, so the
  spec must list each one on purpose.
- **Secrets never go in the spec or in chat.** The spec names a file that holds the
  secret, and the builder reads it.
- **The first conversation is a skill, not a document.** People do not read setup guides.
  The agent asks one question at a time, saves progress, and picks up where it stopped.
- **A build is not finished until it survives a reboot and a restore.**

## Shared or separate server

Share a server when the people live together or would be comfortable with one operator
fixing both at once. Use separate servers when either person runs heavy work, or when one
of them may later take over their own hosting. Moving out later means restoring that one
user's backup on a new host.
