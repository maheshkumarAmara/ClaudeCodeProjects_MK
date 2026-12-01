The user has provided input: $ARGUMENTS

Extract from the input:
- PROVIDER: first token (AWS/AWS_Partner/GCP_Direct/GCP_Partner/Azure/Azure_Partner)
- QUOTE: second token (keep as-is, or prepend Q- if no Q- prefix)
- TO: value after `to:` prefix
- CC: value(s) after `cc:` prefix (comma-join if multiple)
- DATA: value after `--data ` (the base64 string, or empty string if absent)
- RESULT_PATH: the path given after "Write the result to" on a line of its own, if there is one (the app adds it; a
  hand-typed command will not have it)

**Immediately run this exact bash command** (substitute the extracted values):

```bash
/Users/Amara.Maheshkumar/venv/bin/python /Users/Amara.Maheshkumar/Documents/ClaudeCodeProjects_GIT/ClaudeCodeProjects_MK/.claude/commands/render_marketplace_email.py --provider PROVIDER --quote QUOTE --data DATA
```

The command outputs JSON: `{"subject":"...","html":"..."}`.

**Immediately call `send_email`** with:
- to: TO value
- cc: CC value (omit parameter if empty)
- subject: the `subject` field from JSON
- body: the `html` field from JSON
- body_type: `html`

**Then, only if `send_email` succeeded and RESULT_PATH was given**, use the Write tool to create the file at RESULT_PATH
with exactly this JSON (fill in the real values): `{"status": "sent", "to": "<TO>", "subject": "<subject>"}`.
Do not write the file if the send failed or was refused. Write it only after a successful send.

**Then confirm** in one line: provider · quote · to · cc (if any).
