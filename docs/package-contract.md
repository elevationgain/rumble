# The build package contract

A build package says what to build, in pieces small enough to build and check one at a time. Any spec tool can write
one, and so can a person. This page is the reference for `contract` 1: every field, every rule, and what the checker
prints. The checker is [`scripts/spec_package.py`](../scripts/spec_package.py).

A package is a directory with `build-package.json` at its root, plus the files that manifest points to. It's committed
to the repo being built, at any path.

## Example

This is the manifest of [`tests/fixtures/members/`](../tests/fixtures/members/), a complete package that passes.

```json
{
  "contract": 1,
  "package": { "id": "members", "version": "2026-12-22.1" },
  "components": [
    {
      "id": "audit-log",
      "title": "Append-only audit log",
      "owner": "audit-foundation",
      "contract": "components/audit-log.schema.json",
      "failure": "If the entry can't be written, the action it records doesn't happen",
      "concurrency": "Append only; entries are never updated"
    }
  ],
  "decisions": [
    { "id": "d-session-store", "title": "Sessions live in the database", "doc": "decisions/session-store.md" }
  ],
  "slices": [
    {
      "id": "audit-foundation",
      "title": "Record an action in the audit log",
      "doc": "slices/audit-foundation.md",
      "depends_on": [],
      "uses": [],
      "decisions": [],
      "outcomes": [
        { "id": "audit-recorded", "kind": "does", "proof": "local",
          "statement": "Every membership change leaves one audit entry" }
      ]
    },
    {
      "id": "remove-member",
      "title": "Remove a member",
      "doc": "slices/remove-member.md",
      "depends_on": ["audit-foundation"],
      "uses": ["audit-log"],
      "decisions": ["d-session-store"],
      "critical": "Changes who has access",
      "outcomes": [
        { "id": "removed-loses-access", "kind": "never", "proof": "integration",
          "statement": "A removed member never keeps access for more than 30 s" }
      ]
    }
  ],
  "questions": [
    {
      "id": "q-removal-notice",
      "kind": "decision",
      "text": "Is a removed member told by email?",
      "owner": "product",
      "blocks": ["remove-member"],
      "default": "No email is sent",
      "answer": null
    }
  ]
}
```

## Fields

- **Every field is required except `critical`.** An empty list is written `[]`. A question with no default, or no
  answer yet, has `null` there. Leaving the key out is an error.
- **Unknown keys are errors,** except those starting `x-`, which are ignored in every object, whatever they hold.
- **A key may appear only once** in an object.
- **Text** is a string with something other than whitespace in it.
- **A path** is relative to the package directory and uses `/`. It names a regular file inside the package that has
  something other than whitespace in it. It never leaves the package directory on the way, even to come back:
  `../members/x.md` would break once the directory is renamed or copied. `slices/../decisions/x.md` is fine, and so is a
  symlink that resolves to somewhere inside.
- **The manifest is strict JSON in UTF-8,** without a byte order mark.

### Manifest

| Field | Holds |
|---|---|
| `contract` | The integer `1`. It goes up with any change to the fields |
| `package` | The package's own `id` and `version` |
| `components` | List of components |
| `decisions` | List of decisions |
| `slices` | List of slices, at least one |
| `questions` | List of questions |

### `package`

| Field | Holds |
|---|---|
| `id` | An ID. It's outside the namespace the entries share |
| `version` | Text, in any scheme |

### Component

Anything more than one slice relies on. Exactly one slice builds it.

| Field | Holds |
|---|---|
| `id` | An ID |
| `title` | Text |
| `owner` | The ID of the slice that builds it, or `existing` when it's already in the repo |
| `contract` | Path to the file that describes its shape. A `.json` file has to parse |
| `failure` | Text: what happens when it fails |
| `concurrency` | Text: what holds when it's used from several places at once |

`none` is a valid `failure` or `concurrency`: it shows that someone decided.

### Decision

| Field | Holds |
|---|---|
| `id` | An ID |
| `title` | Text |
| `doc` | Path to the decision record |

### Slice

One PR-sized piece of behavior that can be checked when it's done. A design task, a test task and a build task for the
same behavior are one slice; a task list belongs in its `doc`, as a checklist.

| Field | Holds |
|---|---|
| `id` | An ID |
| `title` | Text |
| `doc` | Path to the slice's description |
| `depends_on` | IDs of the slices that have to be built first |
| `uses` | IDs of the components it relies on |
| `decisions` | IDs of the decisions it follows |
| `critical` | Optional. Text: why this slice needs extra care |
| `outcomes` | List of outcomes, at least one |

A slice normally leaves a component it builds itself out of `uses`, because `owner` already says so. Listing it is
allowed.

### Outcome

| Field | Holds |
|---|---|
| `id` | An ID |
| `kind` | `does` or `never` |
| `proof` | Where it can be shown: `local`, `integration`, `deployed` or `evaluation` |
| `statement` | Text: what the software does, or must never do |

- `local`: in the gate.
- `integration`: against a real dependency.
- `deployed`: in a running environment.
- `evaluation`: by measuring against a labelled set.

### Question

| Field | Holds |
|---|---|
| `id` | An ID |
| `kind` | `decision`, or `access` for something another party must provide |
| `text` | Text: the question |
| `owner` | Text: who can answer it |
| `blocks` | IDs of the slices that wait on it |
| `default` | Text: what to assume until it's answered, or `null` |
| `answer` | Text, or `null` while the question is open |

## IDs

- An ID is lowercase letters and digits, in parts joined by single hyphens: `remove-member`.
- Components, decisions, slices, outcomes and questions share one namespace. No two entries in a package have the same
  ID, whatever their kind.
- `existing` is reserved and can't be an entry's ID.
- A list of IDs names each one once.
- An ID keeps its meaning from one version of a package to the next. That's a rule for whoever writes the package:
  `check` sees one version and doesn't verify it.

## Checking a package

```
python3 spec_package.py check <dir> [--slice ID] [--json]
```

The script is one file that uses only the Python standard library. It calls no model and no network, and a copy of it
runs anywhere.

### Errors

An error means the package is broken, and nothing in it can be built. All errors are reported in one run.

| Rule | Fails when |
|---|---|
| `unsupported-contract` | `contract` is anything but the integer `1`. Nothing else is reported with it, since another version has other rules |
| `missing-field` | A required key is left out |
| `unknown-field` | A key isn't in this contract and doesn't start with `x-` |
| `bad-value` | A value has the wrong type, is empty or isn't one of the allowed values; an ID is malformed or reserved; a path contains `\`; a key or a listed ID is repeated; `slices` is `[]` |
| `duplicate-id` | Two entries have the same ID |
| `unknown-reference` | An ID in `owner`, `depends_on`, `uses`, `decisions` or `blocks` names no entry of the right kind |
| `missing-file` | A path doesn't lead to a regular file that can be read |
| `empty-file` | A file is empty, or holds only whitespace |
| `outside-package` | A path is absolute, or leaves the package directory at any point through `..` or a symlink, even if it comes back |
| `invalid-json` | A component's `.json` contract isn't strict JSON in UTF-8 |
| `dependency-cycle` | Slices depend on each other, or one depends on itself. The message lists the members and the links between them. Cycles that share a slice are one error |
| `missing-dependency` | A slice uses a component without depending, directly or through other slices, on the slice that builds it |
| `no-outcomes` | A slice's `outcomes` is `[]` |

A problem isn't reported again as its own consequence, so fixing one can bring up another it was hiding:
- While an entry has no usable ID, or its list can't be read, references that match nothing of that kind aren't
  reported. They may be meant for that entry. The same goes for references to slices when `slices` is `[]`.
- While a slice's `depends_on` is unusable or names something that isn't a slice, or two slices share its ID,
  `missing-dependency` isn't reported for that slice or for those that depend on it.

### Warnings

A warning never changes the exit code. Both limits are first guesses, kept as constants at the top of the script.

| Rule | Warns when |
|---|---|
| `large-doc` | A slice's `doc` is over 20 KB (20,480 bytes) |
| `many-outcomes` | A slice has more than eight outcomes |

### Slice states

A package without errors gets a state for each slice, `ready` or `blocked`. A blocked slice isn't a fault in the
package, and the other slices can still be built. With any error, no states are given.

A slice is blocked by:
- an open question that names it in `blocks` and has no `default`. A question is open while its `answer` is `null`. With
  a `default`, the slice goes ahead on that, for `decision` and `access` alike;
- a slice in its `depends_on` that is itself blocked.

Slices are listed in build order: at each step, the first one in the manifest whose dependencies have all been listed.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | No errors. Without `--slice`, blocked slices don't change this |
| 1 | The package has errors, or the slice given with `--slice` is blocked |
| 2 | The package can't be read: no such directory, no `build-package.json`, or one that isn't a JSON object. Also a usage error, such as a `--slice` ID the package doesn't have |

`--slice` changes only the exit code; the output still covers the whole package. A package with errors exits 1 whatever
`--slice` names. With exit 2 the message is on stderr and stdout is empty.

### Output

One line per problem, then one per slice. `-` stands in when no entry has the problem.

```
warning large-doc remove-member: slices[1].doc: "slices/remove-member.md" is 24100 bytes, over 20480
ready audit-foundation
blocked remove-member: question q-removal-notice
```

With `--json`, one object:

```
{
  "contract": 1,
  "package": {"id": "members", "version": "2026-12-22.1"},
  "ok": true,
  "errors": [],
  "warnings": [
    {"rule": "large-doc", "id": "remove-member", "message": "..."}
  ],
  "slices": [
    {"id": "audit-foundation", "state": "ready", "reasons": []},
    {"id": "remove-member", "state": "blocked", "reasons": [{"question": "q-removal-notice"}]}
  ]
}
```

| Key | Holds |
|---|---|
| `contract` | The version the checker supports, which may not be the package's |
| `package` | The package's `id` and `version`, or `null` when either can't be used or the contract isn't supported |
| `ok` | `true` when there are no errors |
| `errors`, `warnings` | Problems, each with its `rule`, the `id` of the nearest entry that has one (or `null`), and a `message` |
| `slices` | The slices in build order, or `[]` when there are errors. Each of a blocked slice's `reasons` is `{"question": ID}` or `{"slice": ID}` |

This shape and the rule names are stable for `contract` 1. The wording of a `message` isn't.
