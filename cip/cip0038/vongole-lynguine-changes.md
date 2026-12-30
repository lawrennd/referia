# Changes needed in vongole and lynguine for grants by effect

Supporting note for [CIP-0038](../cip0038.md). It lists what referia needs from the other
two repositories. Nothing here is agreed there yet: each repository needs its own CIP or
backlog task, and those take precedence once written.

## The idea

A function's properties are facts about code. They combine upwards, from function to
button, stage and pipeline. A person's grants are facts about that person. referia compares
the two, and neither side knows about the other.

| Layer | Knows | Must not know |
|---|---|---|
| vongole | What each function does | Who is asking |
| lynguine | How those facts combine | Who is asking |
| referia | Who is asking, and what they may trigger | What particular functions do |

## What happens today (checked 2026-12-28)

- vongole has five effect classes: `pure`, `pure-seeded`, `state-passing`, `read-io` and
  `external`. Nine seed functions are `external`. Nothing separates a paid call from a free
  one, or generative AI from an embedding.
- referia adds up effects for each button in `populate_compute_effects`. A function that
  declares no effect adds nothing, unless its name starts with `llm_`.
- Functions passed through `function_args` are not looked at. A compute given `llm_embed`
  that way is counted as having no external effect.
- vongole's LLM code returns only the text of a reply. The token counts are discarded.
- referia's own `LLMManager` estimates usage, but computes in a configuration do not go through
  it. CIP-0038 proposes to retire those estimates.
- Ten of lynguine's access functions declare no effect.

The second and third points are gaps in the external call count that a preview shows today,
whatever becomes of grants.

## vongole

### 1. A finer vocabulary

Suggested needs, declared beside the effect class, which keeps its present meaning:

| Need | Meaning |
|---|---|
| `network` | Data may leave the machine |
| `generative-ai` | A generative model may be used |
| `paid` | The call may cost money |

- A function may have several, or none. "None" must be stated. Leaving it out means unknown.
- `network` and `paid` can depend on the installation as well as the function, because the
  same function may call a hosted service or a local model. The function declares the most it
  might need, and the operator may state that a configured endpoint is local or free.
- `llm_embed` would be `network` and `paid`. Whether embeddings also count as generative AI
  is already an open question in vongole CIP-000F.

### 2. Keep needs apart from claims

CIP-000F's claims are guarantees, such as `no-generative-ai`. A need is close to the
opposite of a guarantee, but the two are used differently:

| | Need | Claim |
|---|---|---|
| Says | This might happen | This does not happen |
| Pipeline has it if | Any step has it | Every step has it |
| Unknown step | Counts as having every need | Breaks the guarantee |
| Compared with | A person's grants | The operator's policy |

They should share names where they describe the same thing. A function that declares the
need `generative-ai` and claims `no-generative-ai` should be refused at registration.

### 3. Report usage

Each model call should make available the model, input and output tokens, and whether the
reply came from a cache. The function's return value should not change, so this needs a
separate channel, such as a collector the caller installs. Usage that a provider does not
report is `unknown`, not zero.

## lynguine

### 4. Combine needs

lynguine owns the interface, so it should answer "what might this compute need?". The answer
covers nested computes, `function_args` and functions called from Liquid. CIP-000F already
asks lynguine for the same list of functions, so one piece of work should serve both.

The result should name the step behind each need, so that referia can explain a refusal.
lynguine's own access functions need declarations too, or they will all be unknown. Declaring
the PDF functions `read-io` would also let them run on several threads, which PyMuPDF does not
support, so the two must be separated first.

### 5. A ceiling when functions are called

`Compute` should accept a set of allowed needs, set by the operator's code and never by a
page. Resolving a function that needs more, or whose needs are unknown, raises an error that
names the function and the need. This catches anything a plan missed. With no ceiling set,
nothing changes.

### 6. Carry usage through

`ComputeOutcome` should carry the usage collected while `call` ran. That works for pooled
calls, where a shared total could credit one row's usage to another.

## What a result was made from

This is a different kind of propagation, and grants do not depend on it. Rerunning a
distance calculation needs no LLM, so the person needs no such grant. The result still
derives from phrases an LLM extracted, so it cannot be described as free of generative AI.

- Permission follows the steps that will run.
- Claims about a result follow its data, through every stage it came from.

vongole CIP-000F's run record covers the components used in one run. A claim about a result
would also need the records of the runs that produced its inputs. That belongs with CIP-000F
and the lynguine CIP it asks for.

## Suggested order

1. **referia:** count undeclared functions and `function_args` as unknown in the preview
   (CIP-0045, step 4).
2. **vongole and lynguine:** report usage (3 and 6). It is useful without grants, and usage
   that is not recorded cannot be recovered later.
3. **vongole:** agree the vocabulary, together with CIP-000F's claim names (1 and 2).
4. **lynguine:** combine needs and enforce the ceiling (4 and 5).
5. **referia:** grants by effect (CIP-0038).
