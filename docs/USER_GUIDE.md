# Apex Agent — User Guide

**Version:** 1.1.1  
**Last Updated:** August 3, 2026  
**Built by:** Lanze Avellanoza at Accenture  

---

## Table of Contents

1. [What is Apex Agent?](#1-what-is-apex-agent)
2. [Getting Started](#2-getting-started)
3. [Chat Interface Tour](#3-chat-interface-tour)
4. [Asking Good Questions](#4-asking-good-questions)
5. [Context Selection](#5-context-selection)
6. [Attaching Files](#6-attaching-files)
7. [Working with Files](#7-working-with-files)
8. [Session Management](#8-session-management)
9. [Understanding the Meters](#9-understanding-the-meters)
10. [Compacting a Session](#10-compacting-a-session)
11. [Working with Working Copies](#11-working-with-working-copies)
12. [Tips and Best Practices](#12-tips-and-best-practices)
13. [Troubleshooting](#13-troubleshooting)

---

## 1. What is Apex Agent?

Apex Agent is an AI chat assistant built directly into your Oracle APEX workspace. It gives you access to Claude Opus — one of the most capable AI models available — with a key difference from a standard AI chat tool: **Claude can see and interact with your live APEX applications in real time**.

When you ask "What regions are on page 5 of app 1000?", Claude doesn't guess — it calls the actual APEX App Builder and reads the answer from your workspace. When you ask Claude to build a new form page, it can create the page, add the regions and items, and show you the result without you touching App Builder at all.

### What Apex Agent can do

- Answer questions about your APEX applications (pages, regions, items, processes, LOVs, navigation)
- Write PL/SQL packages, SQL queries, JavaScript, and CSS for APEX components — following IDM coding standards
- Explain how any part of your APEX app works
- Create, modify, and delete APEX components — safely, via working copies
- Query and explain your Oracle database schema
- Generate downloadable, Accenture-branded documents on request — Word (.docx), PowerPoint (.pptx), Excel (.xlsx), HTML, Markdown, CSV, and plain text
- Keep a per-chat **Files** workspace where generated files, your uploads, and scratch files live — browse, organise, and download them (see Section 7)
- Analyse screenshots and mockups you upload
- Help debug APEX errors and performance issues

### What Apex Agent cannot do

- Access the internet or external systems (it works within your Oracle ADB environment)
- Modify your database or APEX app data — Apex Agent is **read-only against the database and APEX**, running only SELECT queries; it never changes app data. (It *can* create and manage files, but only inside its own sandboxed per-chat Files workspace — it cannot reach outside that folder or see another chat's files.)
- Apply changes to live production apps without your explicit approval (working-copy safety)
- Remember conversations between sessions unless they are in the active session history

---

## 2. Getting Started

### 2.1 Logging In

Apex Agent lives inside your APEX workspace. Log in as you normally would:

1. Navigate to your APEX workspace URL
2. Enter your APEX username and password
3. You will be taken to App 500, Page 1 — the Apex Agent chat interface

There is no separate login. Your APEX credentials control your access to Apex Agent.

### 2.2 Your First Chat

When you open the interface for the first time, you will see an empty chat area. To start:

1. Click in the input box at the bottom of the screen
2. Type a question or request
3. Press **Enter** (or click the Send button)

Claude will respond within a few seconds. You will see the text appear progressively as it is generated — you do not need to wait for the full response before reading.

**Try these first questions:**

- `What applications are in this workspace?`
- `List the tables in the CC_CONVERSION schema`
- `What is Oracle APEX and how does the page processing model work?`

---

## 3. Chat Interface Tour

### 3.1 Sidebar (Left Panel)

The sidebar lists all your conversation sessions.

| Element | Function |
|---|---|
| **New Chat** button (top) | Creates a new empty session |
| Session rows | Click to switch to that session |
| Compact button (⊞) on a session row | Compress the session to save context (see Section 10) |
| Rename | Double-click a session title or use the edit icon to rename it |
| Delete (🗑) | Permanently delete the session and all its messages |
| Compact dot (●) | Indicates the session has been compacted at least once |

Sessions are sorted by most-recently-used, so your active work is always at the top.

### 3.2 Top Bar

The top bar spans the width of the chat area and contains:

| Element | Function |
|---|---|
| **App** dropdown | Select which APEX application to set as context |
| **Page** dropdown | Select which page within the selected app |
| **Schema** dropdown | Select which database schema to use as context |
| **WC badge** | Appears when the selected app is a Working Copy (not production) |
| **ℹ️ button** | Opens the About modal, which includes the Tech Stack reference |
| **Version badge** | Shows the current release (e.g. v1.1.1); click to open Release Notes |

Setting context is optional but highly recommended — see Section 5.

### 3.3 Chat Area (Centre)

The main area shows the conversation. Messages are formatted with role labels:
- **You** — your messages (right-aligned or user-styled)
- **Claude** — Claude's responses (left-aligned or assistant-styled)

Claude's responses support full markdown formatting:
- Code blocks with syntax highlighting (`PL/SQL`, `SQL`, `JavaScript`, `JSON`)
- Bold and italic text
- Numbered and bulleted lists
- Tables
- Headers

### 3.4 Input Bar (Bottom)

| Element | Function |
|---|---|
| Text area | Type your message here |
| **Attach** button (📎) | Attach an image or file to your message |
| **Files** button | Opens the Files workspace for the current chat — browse, upload, organise, and download files (see Section 7) |
| **Send** button | Submit your message |
| File preview | Appears above the input bar when a file is attached |

Keyboard shortcuts:
- `Enter` — Send message
- `Shift+Enter` — Insert a newline without sending

### 3.5 Meters (Top Right)

Two meters show your token usage at a glance. See Section 9 for details.

---

## 4. Asking Good Questions

Apex Agent responds best to clear, specific requests. Here are examples across common use cases.

### 4.1 Inspecting Your App

**Good:**
> "Show me all regions on page 5 of app 1000 — include their names, types, and sequence numbers."

> "What items does the Main Form region on page 12 of app 1000 contain?"

> "List all the dynamic actions on page 7 of app 1000 that fire on a button click."

**Less effective:**
> "Tell me about page 5" *(too vague — set the context selectors first)*

### 4.2 Building New Components

**Good:**
> "Add a new hidden item called P5_MIGSET_ID to the Main Form region on page 5 of app 1000. It should store a NUMBER and default to 0."

> "Create a new APEX page 42 in app 1000 with a form on the MIGSETS table. Include all columns except CREATED_BY and UPDATED_BY."

> "Add a validation to item P12_EMAIL on page 12: check that the value matches the Oracle REGEXP for a valid email address."

### 4.3 Writing PL/SQL and SQL

**Good:**
> "Write a PL/SQL package body for PKG_MIGSET_STATUS with a procedure REFRESH_STATUS(p_migset_id IN NUMBER) that updates the STATUS column based on the count of rows in MIGSET_DETAILS."

> "Write a SQL query that shows the top 10 most recently updated migration sets with their row counts."

### 4.4 Debugging

**Good:**
> "I'm getting ORA-01403 on page 7 of app 1000. Here is the process source: [paste code]. What's causing it and how do I fix it?"

> "My interactive report on page 3 is showing all rows to all users. It should only show rows where ASSIGNED_TO = APP_USER. How do I add that filter?"

### 4.5 Schema Questions

**Good:**
> "What columns does the MIGSETS table have? Show me the column names, data types, and any NOT NULL constraints."

> "What foreign key relationships exist between MIGSETS and MIGSET_DETAILS?"

---

## 5. Context Selection

The **App**, **Page**, and **Schema** dropdowns in the top bar set the active context for your session.

### Why Context Matters

When you set context, Claude's responses become dramatically more specific and accurate. Without context, Claude will still answer general APEX questions but may not be aware of your specific application structure.

With context set, Claude can:
- Read the current state of the selected app/page directly from APEX
- Reference specific region names, item names, and process names in its responses
- Suggest code that uses the correct item names for your app
- Verify that a region or item actually exists before trying to modify it

### How to Set Context

1. Click the **App** dropdown and select your application
2. Click the **Page** dropdown and select a page (the list is populated based on the selected app)
3. Click the **Schema** dropdown and select the relevant database schema

Each dropdown now has a built-in type-to-filter search box. Click the selector button to open the panel, then start typing to filter the list instantly. Press Enter to select the top match, or Escape to close without selecting.

You do not need to set all three. Setting just the app is enough for most questions. Set the page when you are working on a specific page. Set the schema when you are asking database questions.

### Context Persists

Your context selection is saved in your browser and restored on your next visit. You do not need to re-select it every session.

---

## 6. Attaching Files

You can attach files to any message by clicking the **📎 (Attach)** button.

### 6.1 Supported File Types

| Type | Examples | What Claude Can Do |
|---|---|---|
| Images | PNG, JPEG, GIF, WebP | Analyse screenshots, read mockups, explain diagrams |
| PDF | Application specs, documentation | Read and summarise content |
| Word documents | .docx | Extract and analyse document text |
| Excel spreadsheets | .xlsx | Extract sheet data (text/CSV representation) |
| PowerPoint presentations | .pptx | Extract slide text |
| Text | .txt, .csv, .html, .md | Read and analyse content |
| Data / Code | .json, .sql | Parse and explain structure |

### 6.2 Image Resizing

Images larger than 1568 pixels on their longest edge are automatically resized in your browser before being sent. This:
- Speeds up the upload
- Reduces the token cost of the image
- Has no impact on Claude's ability to read the image content

The original file on your computer is not modified.

### 6.3 File Size Limit

The maximum file size is **15 MB**. If you select a file larger than 15 MB, you will see an error message and the file will not be attached. For Office documents and text files, extracted text is capped at 200,000 characters to protect the context window; very large files will be truncated with a notice.

### 6.4 What to Attach

**Useful attachments:**
- A screenshot of an APEX page with a layout error you want Claude to diagnose
- A design mockup (Figma export, hand-drawn photo) you want Claude to build in APEX
- A CSV file with sample data you want Claude to help model into Oracle tables
- A PDF specification document that defines requirements for a new feature

**Attachments that don't add value:**
- Very large PDF files where only a small section is relevant (paste the relevant text instead)
- Files already accessible in the database (ask Claude to query them directly)

---

## 7. Working with Files

Apex Agent can **create files for you**, and every chat has its own **Files** workspace where those files — along with anything you upload — are stored, organised, and downloaded. This is separate from attaching files to a message (Section 6): attaching sends a file *to* Claude to read; the Files workspace is where Claude's generated files and your saved files *live*.

### 7.1 Asking the Agent to Generate a Document

Just ask, in plain language, for the document you want. Claude produces the file, brands it in the Accenture style, and hands it back as a one-click **download chip** inside its reply — click the chip to download.

Supported output formats: **Word (.docx), PowerPoint (.pptx), Excel (.xlsx), HTML, Markdown, CSV, and plain text**.

**Example prompts:**

> "Generate a Word summary of the page audit we just did on app 1000."

> "Build a PowerPoint on the migration set workflow, one slide per stage."

> "Export these rows to Excel."

> "Make a CSV of the columns in the MIGSETS table with their data types."

> "Write up the troubleshooting steps as a Markdown file."

The file also appears in the chat's Files workspace (under `generated/`), so you can come back to it later without scrolling through the conversation.

### 7.2 The Download Chip

When Claude generates a file, it shows an inline **download chip** in its reply — a small labelled button with the file name. Click it to download the file to your computer. The chip stays in the conversation history, so you can re-download a generated file at any time by scrolling back to it.

### 7.3 The Files Workspace

Click the **Files** button next to the message box to open the file explorer for the **current chat**. Each chat has its own workspace, organised into folders:

| Folder | Contents |
|---|---|
| `generated/` | Files Claude created for you |
| `input/` | Files you attached to messages (mirrored here automatically) |
| `scratch/` | A free space for working files |

Inside the explorer you can:

- **Browse** the folder tree and open folders
- **Create folders** to organise your files
- **Rename**, **move**, **copy**, and **cut/paste** files and folders
- **Delete** files and folders you no longer need
- **Download** any file to your computer

**Two ways to act on an item:**
- **Right-click** a file or folder for the full menu (download, rename, move, copy, cut, paste, delete)
- **Per-row buttons** give you the two most common actions directly: **Download** and **Delete**

### 7.4 Adding Your Own Files

You can put your own files into a chat's Files workspace in three ways:

- **Upload button** — click **Upload** in the Files window and pick files from your computer
- **Paste** — copy a file (or image) to your clipboard and paste it into the Files window
- **Drag-and-drop** — drag files from your desktop straight into the Files window

Drag-and-drop now also works **onto the chat itself** — dropping a file on the conversation attaches it to your next message, in addition to the paperclip picker and clipboard paste. Files you attach to a message are automatically mirrored into the chat's `input/` folder, so they are always available in the workspace too.

### 7.5 Files and Deleting a Chat

A chat's files belong to that chat. When you **delete a session** (Section 8), its entire Files workspace — generated files, uploads, and scratch files — is deleted along with it. Download anything you want to keep before deleting the session.

---

## 8. Session Management

### 8.1 Creating a New Session

Click **New Chat** in the sidebar. A new session starts immediately. Sessions are automatically named based on your first message — you can rename them at any time.

### 8.2 Renaming a Session

Double-click the session title in the sidebar, or click the edit (pencil) icon that appears on hover. Type the new name and press Enter.

Good session names help you navigate:
- `MIGSETS form — P12 validation` (working on a specific page)
- `PKG_STAGING_LOAD refactor` (writing a package)
- `App 1000 page audit` (review work)

### 8.3 Switching Between Sessions

Click any session in the sidebar to switch to it. Your current session is preserved — you can switch back and forth at any time.

### 8.4 Deleting a Session

Click the trash icon (🗑) on a session row. A confirmation prompt will appear. Deletion is permanent and removes all messages in the session.

---

## 9. Understanding the Meters

Two meters in the top-right corner show your token usage.

### 9.1 Context Donut (Orange)

The orange circular meter shows how much of the **current session's context window** has been used.

| Reading | Meaning |
|---|---|
| Small (< 30%) | Session is fresh; plenty of room |
| Medium (30–75%) | Session is active; watch this as it grows |
| High (75–100%) | Getting close to the limit; consider compacting |

**Details on hover:** Moving your mouse over the donut shows:
- The exact token count (e.g., "87,342 tokens")
- The percentage of the 200,000-token limit used
- An approximate cost for the current session

**Why it matters:** Claude's memory is limited to 200,000 tokens of conversation history. As your session grows (long conversations, large responses, many tool calls), the context fills up. When it reaches ~75% (150,000 tokens), the system will automatically compact the session to make room.

### 9.2 Daily Budget Bar (Green)

The green horizontal bar shows how much of your **daily token quota** has been used.

| Reading | Meaning |
|---|---|
| Bar nearly empty | Most of your daily budget remains |
| Bar half-full | Mid-day usage; budget should last |
| Bar nearly full | Approaching your daily limit |
| Bar full / red | Daily limit reached; no new messages until midnight UTC |

**Default limit:** 1,000,000 tokens per day. This is generous — a typical heavy day of APEX development uses 50,000–200,000 tokens.

**Reset time:** Midnight UTC. Check with your administrator if you need a higher limit.

---

## 10. Compacting a Session

### 10.1 What Compaction Does

Compaction is a way to "summarise and reset" a long session without losing the important context. When you compact:

1. Claude reads your entire conversation history
2. Claude writes a dense, structured summary covering:
   - All APEX components discussed (names, IDs, page numbers)
   - Decisions made and code generated
   - Bugs fixed and their resolutions
   - The overall project context
3. Your original messages are replaced with this compact summary
4. The orange context donut resets to a low percentage

The summary preserves the **facts and decisions** of your session, but not the exact wording or step-by-step back-and-forth.

### 10.2 When to Compact

**Good times to compact:**
- The context donut is above 60% and you have more work to do
- You have resolved one feature and are starting a new sub-task in the same session
- Before a long complex task that will generate many tool calls

**When NOT to compact:**
- If you may need to refer back to specific earlier messages word-for-word
- At the very start of a session (nothing to compact yet)

### 10.3 How to Compact

Click the ⊞ compact button on the session row in the sidebar. Confirm the action in the prompt that appears. Compaction takes 5–15 seconds.

### 10.4 The Compact Dot Indicator

After compaction, a small dot (●) appears next to the session title. This is a reminder that the session has been compacted at least once, so the full original history is no longer available.

### 10.5 Auto-Compact

If the context window reaches 75% of capacity during an active exchange, the system automatically compacts the session before processing your next message. You will notice a brief pause. This is normal — Claude will continue responding after the compaction completes.

---

## 11. Working with Working Copies

### 11.1 What is a Working Copy?

A Working Copy (WC) is a safe, isolated clone of your APEX application. When Claude makes changes to an app (adding a region, modifying a process, etc.), it works on the Working Copy first — never on your live production app.

Think of it like a development branch in Git. You can inspect the changes, reject them, or approve them before they go live.

### 11.2 The WC Badge

When the selected app context is a Working Copy, a **WC** badge appears in the top bar. This is your reminder that you are working in a safe clone.

### 11.3 Safe Mutation Workflow

When you ask Claude to make a change:

1. Claude creates (or uses an existing) Working Copy of your app
2. Claude applies the change to the Working Copy
3. Claude shows you a **diff** — a summary of what changed
4. You review the diff and either:
   - **Approve** → Claude applies the changes to the production app
   - **Reject** → No changes are made to production; you can ask Claude to try differently

This means you can safely say "Add a new text item P5_NOTES to the form" without worrying about accidentally breaking something.

### 11.4 Reviewing a Diff

The diff will be shown in the chat in a structured format:
```
+ Added: Region "Notes" (type: HTML, sequence: 30)
+ Added: Item P5_NOTES (type: Textarea, region: Notes)
~ Modified: Process SAVE_FORM — INSERT statement updated to include P5_NOTES column
```

Review this carefully before approving. If anything looks wrong, tell Claude what to change instead.

---

## 12. Tips and Best Practices

### 12.1 Be Specific About App and Page Numbers

Always include the app ID and page ID in your requests, or set them in the context selectors. This prevents Claude from asking clarifying questions.

**Instead of:** "Add a button to the form"  
**Say:** "Add a CANCEL button to the Main Form region on page 12 of app 1000, which navigates to page 10"

### 12.2 Use One Session per Feature

Keep a separate session for each feature or task you are working on. This keeps your context focused, reduces clutter, and makes it easy to resume work later.

### 12.3 Paste Error Messages in Full

When debugging, paste the complete error message including the ORA- code, the package name, the line number, and (if safe) the relevant code. The more Claude sees, the better the diagnosis.

### 12.4 Ask Claude to Explain Before Doing

For any significant change, ask Claude to explain what it plans to do before requesting it act. This surfaces any misunderstandings before anything is changed.

**Example:** "Before making any changes, explain what you would do to add a working copy of app 1000 and add a P12_STATUS item to the form."

### 12.5 Use Context Selectors Consistently

Set the app and page in the context selectors at the start of each session. This saves tokens (Claude doesn't need to look up the app list each time) and makes Claude's answers more targeted.

### 12.6 Compact Proactively

Don't wait for auto-compact to trigger. If you have been working in a session for more than an hour and the context donut is above 40–50%, compact it proactively. This gives you a clean, efficient context for the rest of your work.

### 12.7 Check the Diff Before Approving

Never approve a diff without reading it. Even simple requests can have unexpected side effects. Claude will always show you the changes before applying them — read them.

---

## 13. Troubleshooting

### 13.1 Black Screen or Interface Not Loading

**Symptom:** The page appears blank or shows a loading spinner indefinitely.

**Solution:** Hard-refresh the page (`Ctrl+Shift+R` or `Cmd+Shift+R`). If the issue persists, clear your browser cache and reload.

### 13.2 Session Not Loading After Click

**Symptom:** You click a session in the sidebar but the chat area stays blank or shows the previous session.

**Solution:** Start a new chat. The old session data may have been lost or corrupted. If the session contained important work, contact your administrator to check the database.

### 13.3 Daily Budget Exceeded

**Symptom:** You see a message like "Daily token limit exceeded. Resets at midnight UTC."

**What it means:** You have used your daily token allocation (default 1,000,000 tokens). No new messages can be sent until midnight UTC.

**Solutions:**
- Wait until midnight UTC for the quota to reset
- Contact your administrator to increase your daily limit (`APAG_USER_LIMITS` table)
- If your usage is consistently this high, ask for a limit increase

### 13.4 Very Slow First Response

**Symptom:** It takes more than 10 seconds to see the first token of a response.

**Likely causes:**
- Claude API cold-start (first request after a period of inactivity)
- High load on the Azure AI Foundry endpoint
- A very large context window (many turns + file attachments)

**Solution:** This is usually transient. If it persists for more than 30 seconds, try refreshing and resending. If the problem recurs consistently, notify your administrator.

### 13.5 "Connection lost. Please refresh."

**Symptom:** A toast notification appears saying connection was lost.

**Solution:** Refresh the page. If you were mid-session, the session is saved in the database — click the session in the sidebar to reload it.

### 13.6 Response Ended Abruptly / Incomplete

**Symptom:** Claude's response appears to stop in the middle of a sentence or code block.

**Likely cause:** The `AGENT_MAX_TOKENS` limit was reached, or a streaming error occurred.

**Solution:** Ask Claude to continue: "Please continue from where you left off." If the response was code, ask for the specific section that was cut off.

### 13.7 Tool Error in Response

**Symptom:** Claude mentions something like "I encountered an error calling the APEX tool: [error message]."

**Likely causes:**
- The referenced app/page does not exist in the workspace
- The MCP daemon is not running
- A permissions issue with the database

**Solution:** Verify the app ID and page ID are correct. If the issue persists, notify your administrator to check the MCP daemon status (`apex-mcp/scripts/start-daemon.sh status`).

### 13.8 File Upload Fails

**Symptom:** After selecting a file, an error message appears.

| Error | Cause | Solution |
|---|---|---|
| "File too large" | File exceeds 15 MB | Compress the file or select a smaller one |
| "Unsupported file type" | MIME type not in allowed list | Convert to a supported format (PDF, PNG, JPEG, DOCX, XLSX, TXT) |
| "Upload failed" | Network error or APEX session expired | Re-login and try again |

---

*End of User Guide*

---

**Questions or issues?** Contact Lanze Avellanoza at Accenture, or open an issue in the project repository.
