# AI agent and FAQ retrieval flow

This note explains how `config.py`, `agent_provider.py`, and `agent.py` work together when ChatPilot creates a support reply draft.

## What each file does

| File | Responsibility |
| --- | --- |
| `backend/app/config.py` | Loads environment settings such as whether AI is enabled, the provider URL and secret key, model name, request/run timeouts, and maximum agent steps. |
| `backend/app/services/agent_provider.py` | Connects to an OpenAI-compatible Chat Completions endpoint. It sends messages and tool definitions, then converts the provider response into `Completion` and `ToolCall` objects. It also contains `FakeLLM` for development and tests. |
| `backend/app/services/agent.py` | Runs the agent loop: builds bounded conversation context and instructions, offers tools, executes tool requests in application code, returns tool results to the model, and validates the final reply and citations. |

The conversation API connects these pieces: it selects the real or fake provider, supplies the workspace-scoped FAQ search function, and calls `draft_reply` (`backend/app/api/conversations.py`). FAQ matching itself is in `backend/app/services/faq_search.py`.

## Tool-calling and retrieval cycle

```mermaid
sequenceDiagram
    participant API as conversations API
    participant Agent as agent.py
    participant Provider as agent_provider.py
    participant Model as Configured AI model
    participant Search as workspace FAQ search

    API->>Agent: draft_reply(conversation, history, provider, search)
    Agent->>Agent: Build system instructions and bounded history
    loop Up to AI_MAX_STEPS, within run timeout
        Agent->>Provider: complete(messages, tools)
        Provider->>Model: Chat Completions request (tool_choice=auto)
        Model-->>Provider: Tool call(s) or final content
        Provider-->>Agent: Completion
        alt search_faq requested
            Agent->>Search: Search FAQ using query
            Search-->>Agent: Matching FAQs for this workspace
            Agent->>Agent: Add FAQ results as tool message
        else escalate requested
            Agent-->>API: Escalated draft result
        else final response
            Agent->>Agent: Parse JSON and verify citations came from retrieved FAQs
            Agent-->>API: Draft, citations, or escalation
        end
    end
```

In practical terms, this is a **tool-calling agent with a retrieval-augmented generation (RAG) step**. The model decides whether it needs `search_faq`; the application, not the model, performs that search and returns the results. The model can then use those retrieved FAQ facts to draft a grounded answer. The search currently uses workspace-scoped keyword overlap and a phrase bonus over FAQ questions and answers; it is not vector or embedding search.

## Step by step

1. The draft endpoint checks `AI_ENABLED`. If enabled, it creates `OpenAICompatibleProvider`; otherwise development/test uses `FakeLLM`. Other environments return an AI-disabled error.
2. `config.py` provides the provider model, base URL, API key, request timeout, agent run timeout, and step limit. The provider uses these settings to call `/chat/completions` with `tool_choice: "auto"`.
3. `agent.py` prepares a system instruction plus recent conversation history with size bounds. It advertises two function tools: `search_faq(query)` and `escalate(reason)`.
4. The model may request a tool. For `search_faq`, `agent.py` calls the callback supplied by the API. That callback invokes `search_faqs` with the authenticated workspace ID, so results are limited to that workspace.
5. The application adds the matched FAQ excerpts as a tool result and calls the model again. This request/response/tool-result cycle can repeat until the model returns a final answer or the configured step limit is reached.
6. `agent.py` accepts a final answer only when it is valid JSON with a non-empty reply and citations that refer to FAQs actually retrieved during this run. Missing search results, explicit escalation, invalid output, or exhausted steps produce an escalated result rather than an ungrounded draft.
7. The API records the draft run and returns the draft for human review. The model does not send the customer message itself.

## Configuration in brief

- `AI_ENABLED`: selects whether to use the configured AI provider. When enabled, startup validation requires `OPENAI_API_KEY`.
- `OPENAI_BASE_URL`: provider-compatible API root; defaults to OpenAI's API root.
- `OPENAI_API_KEY`: secret used for the authorization header; it should come from environment/secret configuration.
- `AI_MODEL`: model identifier sent in the completion request (defaults to `gpt-4o-mini`).
- `AI_TIMEOUT_SECONDS`: timeout for an individual provider request.
- `AI_RUN_TIMEOUT_SECONDS`: overall time budget passed to the agent loop.
- `AI_MAX_STEPS`: maximum number of model/tool loop iterations.

## Short mental model

**Config chooses and limits the provider → provider exchanges messages with the model → agent interprets the model's tool request and runs the FAQ lookup → retrieved facts go back to the model → agent validates the cited draft for human review.**
