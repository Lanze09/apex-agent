<!-- converted from Apex_Agent_User_Guide.docx -->

APEX AGENT
USER GUIDE
User Guide
How to Use Apex Agent — For APEX Developers and Admins
──────────────────────────────────────────────────


# Welcome to Apex Agent
Apex Agent is your AI-powered Oracle APEX development assistant. Powered by Claude Opus — one of the world's most capable AI models — it lets you ask questions, inspect your APEX apps, build new components, run SQL, and get expert guidance, all in plain English, directly inside your Oracle APEX workspace.

# 1. Getting Started
## 1.1 Logging In
Navigate to your Oracle APEX workspace and open App 500 (or follow the link your administrator provided). Log in with your APEX credentials. You'll be taken directly to the Chat page.
## 1.2 Your First Chat
Type your question in the input bar at the bottom and press Enter (or click the Send button). Claude will respond in seconds, streaming the answer in real time.

# 2. Interface Tour
## 2.1 Top Bar

## 2.2 Sidebar

## 2.3 Chat Area
Your messages appear on the right (purple gradient). Claude's responses appear on the left (dark card). Code blocks are syntax-highlighted and long ones are collapsed — click to expand. Tables render inline with horizontal scroll for wide results.
## 2.4 Input Bar

# 3. Understanding the Meters
## 3.1 Context Window Donut (Orange)
The orange donut at the bottom-left of the sidebar shows how full your current session's context window is. The AI can hold up to 200,000 tokens of conversation history at once.


## 3.2 Daily Budget Bar (Green)
The green bar shows how much of your daily token allowance you've used across all sessions today. The default limit is 1,000,000 tokens per day. The quota resets at midnight UTC.

# 4. Managing Sessions
## 4.1 Starting a New Chat
Click '+ New Chat' in the sidebar. Each new chat starts with a clean context — previous conversations don't consume your context window.
## 4.2 Renaming a Chat
Hover over any chat in the sidebar and click the pencil icon. Type the new name and press OK.
## 4.3 Compacting a Session
When a session gets long (many messages), compacting summarises the entire history into a concise reference document. This frees up context window space so you can keep working without starting over.

Compact via: (a) click the orange donut, or (b) hover the chat in the sidebar and click the compress icon.

After compacting: the session shows a purple dot, and only 2 messages appear — the compact summary and Claude's acknowledgement. Claude retains full awareness of all previous decisions and findings.

# 5. Attaching Files and Images
Click the paperclip button or paste an image directly (Ctrl+V / Cmd+V) to attach a file. Supported types:

Maximum file size: 10 MB. Images are shown as thumbnails in the chat.
# 6. Tips for Best Results
Be specific — reference exact page numbers, region names, column names.
Set context first — select the app/page/schema before asking about it.
Use follow-up questions — Claude remembers the full conversation.
Attach screenshots — paste images of UI issues for faster diagnosis.
Ask for explanations — Claude can explain APEX concepts, PL/SQL patterns, and more.
Review before applying — for mutations, always check the dry-run output before confirming.
# 7. Troubleshooting

| Version | 1.0 |
| --- | --- |
| Date | July 17, 2026 |
| Classification | Built by Lanze Avellanoza — Accenture |
| Application | Apex Agent — Oracle APEX 24.2, App 500 |
| What can I ask?
• "Show me all regions on Page 5 of App 1000"
• "What columns does the CONV_JOBS table have?"
• "Add a select list item P5_STATUS to the Main region"
• "Write a PL/SQL process that logs user actions to AUDIT_LOG"
• "Review Page 12 for coding standards issues"
• "What's the difference between a Dynamic Action and an Application Process?" |
| --- |
| Tip: Context Selection
Before asking about a specific app or page, select it from the dropdowns in the top bar. This tells Claude exactly which app/page/schema you mean — no need to repeat it in every message. |
| --- |
| Element | What it does |
| --- | --- |
| App dropdown | Select the APEX application you're working on |
| Page dropdown | Select a specific page within that app |
| Schema dropdown | Select the database schema for SQL questions |
| WC badge (purple) | Appears when the selected app is a Working Copy |
| Context label | Shows 'Working on Page X of App Y (name)' |
| Element | What it does |
| --- | --- |
| + New Chat button | Starts a fresh conversation |
| Chat list | All your past chats — click to reload a session |
| Purple dot | This session has been compacted (history summarised) |
| Pencil icon (hover) | Rename the chat |
| Compress icon (hover) | Manually compact this chat |
| Trash icon (hover) | Permanently delete this chat and all messages |
| Meters area (bottom) | Context donut + daily budget bar |
| Element | What it does |
| --- | --- |
| Text area | Type your message — Shift+Enter for a new line, Enter to send |
| Paperclip button | Attach a file or image |
| Send button (arrow) | Send message |
| Stop button (square) | Cancel Claude's response mid-stream |
| What you see | What it means |
| --- | --- |
| 0–50% (dim orange) | Plenty of space — no action needed |
| 50–75% (brighter orange) | Approaching the threshold — consider compacting soon |
| 75–90% (deep orange) | High usage — Claude will auto-compact before your next message |
| 90–100% (red) | Critical — compact immediately |
| % in centre | Current percentage of 200K context used |
| Hover tooltip | e.g. '45.2K / 200K tokens (22%) | ~$0.68' |
| Clicking the donut
Click the orange donut to manually compact the current session. You'll see a confirmation prompt. The donut will spin, then the session reloads with a compact 2-message history (summary + acknowledgement). |
| --- |
| Bar colour | Usage level |
| --- | --- |
| Green | Under 70% — normal usage |
| Yellow | 70–85% — moderate usage |
| Orange | 85–95% — high usage |
| Red | 95–100% — near or at limit |
| When to compact?
Compact when:
• The context donut is above 70–75%
• Claude starts forgetting earlier details
• You're about to start a new major task in the same session

You cannot undo a compaction, but all prior messages are safely summarised — nothing is lost, just condensed. |
| --- |
| File Type | Extension(s) | Notes |
| --- | --- | --- |
| Images | .png, .jpg, .gif, .webp | Auto-resized to max 1568px wide — Claude can see and describe them |
| PDF | .pdf | Claude can read and reference the content |
| Text/CSV | .txt, .csv | Tabular data, logs, configuration files |
| JSON | .json | API responses, config, data exports |
| Markdown | .md | Documentation, notes |
| Excel | .xlsx | Spreadsheet data |
| Problem | Solution |
| --- | --- |
| Chat area is blank / black after reload | Press Ctrl+Shift+R to hard-refresh. If it persists, start a new chat. |
| Session not loading | Click '+ New Chat'. Your history is saved — try clicking the session again after a moment. |
| 'Daily token limit reached' message | Your daily quota of 1,000,000 tokens has been used. It resets at midnight UTC. |
| Responses seem to forget earlier context | The context window may be full. Click the donut to compact the session. |
| File won't upload | Check the file is under 10 MB and is a supported type (PNG/JPG/PDF/CSV/JSON/MD/XLSX). |
| Send button not responding | Wait for the current response to finish, or click the Stop button first. |
| WC badge unexpected | You may have selected a Working Copy app. Switch to the source app in the App dropdown. |