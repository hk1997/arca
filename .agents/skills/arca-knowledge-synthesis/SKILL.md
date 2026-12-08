---
name: arca-knowledge-synthesis
description: Synthesizes raw Arca inbox captures (WhatsApp forwards, stock charts, daily notes) into incremental, high-signal Second Brain dossiers, memories, and todos while pruning noise and preserving raw references. Use when asked to "synthesize my Arca inbox", "prune my second brain", "distill today's WhatsApp notes", or "update my research dossiers".
---

# Arca Second Brain — Knowledge Synthesis Skill

This skill implements Arca's **Two-Layer Knowledge Engine** (`Raw Capture -> Incremental Distilled Knowledge`) at $0 extra API cost using only **2 MCP calls** (`brain_synthesis_inbox` + `brain_commit_synthesis`).

## Core Philosophy
1. **Never lose ground truth:** Raw WhatsApp forwards, charts, and daily brain dumps are **archived as verbatim `raw_ref` items**, never silently overwritten without provenance.
2. **Compound, don't fragment:** Prefer **updating an existing Living Dossier** (`existing_dossiers[].id`) over spawning a new standalone note every time a stock, macro theme, or personal project comes up again.
3. **Aggressive noise pruning:** Strip greetings ("Hi Folks, good morning"), forwarding filler, emojis, redundant chatter, and mark pure junk (`"test"`, accidental clicks) in `prune_noise_ids`.
4. **Domain-general:** Works across *everything* captured during the day — investment commentary (e.g. Akshat Global Community), personal admin/todos, travel, home, health/workouts, and ideas.

---

## Step-by-Step Procedure

### Step 1: Fetch the Synthesis Inbox (1 Read-Only Call)
Call `brain_synthesis_inbox(include_recent_days=0, limit=50)` (pass `include_recent_days=1` if the user also wants today's non-WhatsApp web/quick notes synthesized).

Inspect all 3 returned sections:
- `pending_raw_items`: unsynthesized raw logs (text, tags, tickers, S3 attachment URLs/filenames)
- `existing_dossiers`: active distilled dossiers & pinned memories to update incrementally
- `recent_tracker_activity`: recent Akshat / Wisdom Hatch trades & allocation diffs for grounding investment notes

If `pending_raw_count == 0`, report that the inbox is already clean and stop.

### Step 2: Cluster, Prune & Synthesize
Group `pending_raw_items` into logical buckets:

1. **Pure Noise -> `prune_noise_ids`**
   - Test messages (`"test"`), empty greetings, broken forwards with zero signal.

2. **Investment & Research Threads -> Living Dossiers (`type="memory"`, `tags=[..., "research", "dossier"]`)**
   - Cluster consecutive or thematically linked messages/charts (e.g. multiple Akshat forwards on `AVGO`, `Indian Equities`, `BTC`).
   - Check `existing_dossiers` for a matching ticker or theme dossier. If one exists, **reuse its `id`** and integrate the new dated insight instead of duplicating.
   - Structure `content` crisply in Markdown:
     ```markdown
     **Core Thesis**
     - 1-3 ultra-dense bullets capturing the underlying thesis or framework.

     **Evidence & Context**
     - Concrete numbers, valuation context, chart takeaways, and cross-references from `recent_tracker_activity` (e.g. Fund 2 trade price/weight).

     **Evolution Log**
     - `YYYY-MM-DD`: Crisp 1-line summary of the new signal.

     **Open Questions / Counter-Thesis**
     - 1-2 critical questions to verify independently (for learning, not blind copying).
     ```
   - Set `tickers` (uppercase), `sentiment` (`bullish` / `bearish` / `cautious` / `neutral`), `search_keywords` (5-8 recall synonyms), `source_refs` (all contributing raw IDs), and `carry_attachments: true` (so chart photos remain visible directly on the dossier!).

3. **Actionable Reminders / Tasks -> `type="todo"`**
   - Extract concrete action items with `date` (`YYYY-MM-DD` if mentioned) and `priority` (`low` / `medium` / `high`).

4. **Personal Facts / Admin / Workouts / Ideas -> `type="memory"` / `"note"` / `"workout"`**
   - Distill into crisp, high-recall entries with 5-8 `search_keywords`, preserving `visibility` (`solo` unless explicitly `#shared` / household).

### Step 3: Commit Atomically (1 Batch Write Call)
Call `brain_commit_synthesis` ONCE with:
- `upserts`: all new or updated distilled dossiers, memories, and todos
- `archive_raw_ids`: every non-noise raw item ID that was synthesized (moves to `raw_ref` archive with back-pointers)
- `prune_noise_ids`: every pure-noise raw item ID
- `summary`: concise 1-line changelog of what was synthesized

### Step 4: Present a Crisp Digest to the User
Report in a short markdown summary:
- **Dossiers created / updated** (with tickers & sentiment)
- **Todos extracted** (if any)
- **Raw items archived as references** (`N`) and **noise pruned** (`M`)
- **1-2 sharpest takeaways or open questions** worth reviewing next.
