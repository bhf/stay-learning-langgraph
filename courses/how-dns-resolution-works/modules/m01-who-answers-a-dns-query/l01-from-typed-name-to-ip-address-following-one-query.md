# From Typed Name to IP Address: Following One Query

By the end of this lesson you will be able to:
- Name the participants in a full DNS lookup and the order in which they are contacted
- Describe what a recursive resolver does that an authoritative server does not
- Trace a lookup for an unseen domain such as shop.example.co.uk, stating who is asked at each step and what each reply contains
- Distinguish a DNS resolution failure from a connection failure in two described symptom reports

## Introduction

You type www.orbitfoods.com into a browser on a laptop in a small office, press Enter, and the retailer's homepage appears. Nothing about that feels remarkable. But something happened between the keystroke and the first byte of the page: a name got turned into an address, and somebody had to be asked.

This lesson follows that one query from the moment it leaves your keyboard to the moment an address comes back. By the end, you will be able to draw the full chain of who gets asked, in order. You will also be able to tell a failure to find an address apart from a failure to connect to one. The two faults look identical from the browser window, but they happen at different moments and for different reasons.

## Motivation

Two reports land in the same afternoon from the same small office. One person says the internal status page "cannot be found" — the browser gives up in under a second. Another says the same page hangs on "connecting" for thirty seconds before failing. Both get written up the same way: "the site is down."

They are not the same fault. Whatever went wrong in the first case happened before an address existed for that name. Whatever went wrong in the second happened after an address was already in hand. Treating "DNS is slow" and "the network is slow" as the same sentence is the habit this lesson breaks, and it starts with naming the step that comes first.

That step is name resolution: turning a name like status.internal into the address a computer needs to open a connection. Everything else in this lesson is about how that translation actually happens, and where it can fail.

## Theory

### There is no single server that knows everything

Picture one giant server somewhere that holds every domain name in the world and answers instantly. It is a comfortable mental model, and it is wrong. No machine holds every mapping from name to address — the namespace is enormous, it changes constantly, and no single organisation owns all of it.

DNS solves this by splitting the work: each server holds a slice of the namespace, and knows how to point toward the next slice. A lookup does not ask one all-knowing server. It walks a chain of servers, each narrowing the search, until it reaches the one that holds the answer for that specific name.

Here is who is in that chain, in the order a lookup actually contacts them:

1. **Stub resolver** — a small piece of software on your own machine. This is the one running on your laptop right now; every lookup starts here. It does not know any answers itself. It hands the name to something that does.
2. **Recursive resolver** — usually run by your office network or ISP. It receives the name from the stub resolver and does the actual walking: asking one server after another until it has an address to return.
3. **Root server** — the top of the hierarchy. It does not know where orbitfoods.com lives, but it knows which servers handle the `.com` part of every name.
4. **TLD server** — handles one top-level domain, such as `.com` or `.uk`. It does not know where orbitfoods.com lives either, but it knows which server handles that specific domain.
5. **Authoritative nameserver** — holds the actual records for orbitfoods.com, and for no domain outside it. This is the only participant in the chain that can hand back an address.

Each server above answers for a **zone**: the slice of the namespace it actually holds records for. The root's zone is the top of the tree. A TLD server's zone is one suffix, like `.com`. An authoritative nameserver's zone is one domain and everything under it.

When a server is asked about a name outside its zone, it does not fail. It sends back a **referral**: a reply that says, in effect, "not me — ask this other server." The root refers the recursive resolver to a TLD server; the TLD server refers it onward again. The arrangement that makes this possible — one zone formally handing off responsibility for a portion of the namespace to another server — is called **delegation**. Referrals are what a lookup sees; delegation is the agreement that makes those referrals meaningful rather than arbitrary.

One more thing worth saying plainly: a recursive resolver may already hold an answer from an earlier lookup, in which case it skips straight to returning it. How long it holds that answer, and what happens once it expires, is a question for a later lesson.

The diagram below shows one lookup moving through this chain. Every server before the last one hands back a pointer to the next server, never an address. Only the authoritative nameserver hands back an address.

```mermaid
sequenceDiagram
    accTitle: One DNS lookup walking the delegation chain
    accDescr: The stub resolver asks the recursive resolver, which asks a root server and gets a referral to a TLD server, asks the TLD server and gets a referral to an authoritative nameserver, then asks the authoritative nameserver and gets back an address. Only the last reply is an address; every earlier reply is a referral.
    participant Stub as Stub resolver
    participant Rec as Recursive resolver
    participant Root as Root server
    participant TLD as TLD server
    participant Auth as Authoritative nameserver
    Stub->>Rec: Resolve name
    Rec->>Root: Ask about name
    Root-->>Rec: Referral: TLD
    Rec->>TLD: Ask about name
    TLD-->>Rec: Referral: authoritative
    Rec->>Auth: Ask about name
    Auth-->>Rec: Address
    Rec-->>Stub: Address
```

**Key insight:** the recursive resolver is the only participant that asks questions on somebody else's behalf and keeps chasing referrals until it has an address. The authoritative nameserver does the opposite: it answers only for the zones it holds, and it never chases anything for anyone. Root servers and TLD servers do not answer for orbitfoods.com at all — they only know who to ask next. Mixing these roles up is the second most common mistake, after believing in one all-knowing server. It is worth fixing now, before the chain gets longer in the next section.

### Resolution finishes before any connection starts

A browser cannot open a connection to a name. It can only open a connection to an address, and it will not have one until the chain above has finished and handed one back. That means resolution and connection cannot overlap: one runs to completion before the other begins.

This gives you a fixed boundary to reason against. If an address came back, resolution succeeded — whatever happens next, including a hang or an error, belongs to the connection phase, not the naming phase. If no address ever came back, nothing was ever connected to, because there was nothing yet to connect to. Recall the two office reports from the motivation section. One of them will turn out to sit entirely on one side of this boundary, the other entirely on the other side. The example section works that out.

```mermaid
flowchart LR
    accTitle: Resolution completes before connection can begin
    accDescr: A name enters resolution and only leaves it once an address exists. Only after an address exists can a connection attempt start. A fault before the address exists is a resolution fault; a fault after is a connection fault.
    A[Name typed] --> B[Resolution]
    B --> C{Address returned}
    C -->|Yes| D[Connection attempt]
    C -->|No| E[Resolution failure]
    D --> F[Connection failure or success]
```

## Example

### Walking www.orbitfoods.com from an empty cache

This is the chain from the theory section, walked with nothing cached and every step spelled out.

1. **Browser hands the name to the stub resolver on the laptop.** The stub resolver holds no answers itself; its only job is to pass the request onward.
2. **Stub resolver asks its configured recursive resolver, then waits.** From this point, the recursive resolver does all the work — the stub resolver makes one request and receives one final answer.
3. **Recursive resolver asks a root server; gets a referral to .com.** The root server does not hold anything for orbitfoods.com. It only knows which servers handle every name ending in `.com`, so that is what it hands back.
4. **Recursive resolver asks a .com TLD server; gets a referral to orbitfoods.com nameservers.** The TLD server's zone is `.com` as a whole, not this one domain within it, so it refers onward again rather than answering.
5. **Recursive resolver asks the authoritative nameserver; gets the address.** This server's zone is orbitfoods.com specifically. It is the first participant in the chain actually allowed to answer, and it does.
6. **Recursive resolver returns the address to the stub; browser now connects.** Resolution is finished. Everything that happens from here — opening a connection, sending the HTTP request, loading the page — belongs to a different phase entirely.

Four round trips happened before the browser had anything to connect to: one from the stub to the recursive resolver, and three more from the recursive resolver outward. Three of those four replies were referrals. Only the last one was an address.

### Finishing the walk for stock.harbourbooks.co.uk

Here is the same chain for a `.co.uk` name, most of it filled in. The suffix looks unfamiliar, but nothing about the chain actually changes. Finish the last two steps yourself before reading on.

1. Stub resolver passes the name to the recursive resolver.
2. Recursive resolver asks a root server; gets a referral to .uk. The TLD here is `.uk`, not `.co.uk` — `.co.uk` is one name registered under the `.uk` TLD, the same way orbitfoods.com is one name registered under `.com`.
3. Recursive resolver asks a .uk TLD server; **reply withheld.**
4. Recursive resolver asks whoever that reply named; **reply withheld.**

Work out what the `.uk` TLD server refers the recursive resolver to, and which participant finally hands back an address. The guided practice section confirms the answer — do not skip ahead to it yet.

### The browser retrying a stalled connection

Suppose the browser already has an address for status.internal and has started sending packets, but nothing comes back, so it retries. This looks, from the outside, like the site failing. It is tempting to fold it into the same category as everything else in this lesson.

**Why it does not belong here:** no name is being translated. The address was already returned before the retries started, so resolution finished successfully some time ago. Nothing about a stalled connection can be a resolution failure, no matter how long it hangs or how many times it retries.

### Two reports about the same internal status page

Two colleagues report trouble reaching the same internal status page on the same afternoon.

- **Case A:** the name never returns an address. Trying the same page by its raw IP address, when someone happens to know it, works fine.
- **Case B:** an address comes back in 15 milliseconds. The connection then hangs for thirty seconds before failing.

Both look, from the browser, like "the site won't load." Duration does not distinguish them — Case A fails fast and Case B fails slowly, which is the opposite of what "DNS is the slow one" would predict. What actually varies between them is whether the name-to-address step ever completed at all. Case A never got an address, so it is a resolution failure. Case B got one almost instantly, so whatever comes after belongs to the connection phase.

## Guided Practice

**Prompt 1.** Before reading further, write down the five participants in a DNS lookup, in the order they are contacted, and mark which one runs on your own machine.

Check your answer: stub resolver (yours), recursive resolver, root server, TLD server, authoritative nameserver. Two mistakes show up here most often. If you wrote "the resolver looks it up" without naming the three servers it talks to, that is one of them. If you had the root server holding the actual address, that is the other. Go back over the theory section before continuing if either applies.

**Prompt 2.** Before reading further, commit to an answer for the withheld steps in the harbourbooks.co.uk example: what does the `.uk` TLD server refer to, and who returns the final address?

Check your answer: the `.uk` TLD server refers the recursive resolver to the authoritative nameservers for harbourbooks.co.uk — the whole domain, not `.co.uk` on its own. `.co.uk` is not itself a zone with an authoritative nameserver for this domain. Those nameservers then return the address for stock.harbourbooks.co.uk. Nobody before that last step held an address at all.

**Prompt 3.** A colleague tells you: "recursive and authoritative servers do the same job — they're only under different ownership." In your own words, write two sentences explaining why that is wrong.

Once you have written your two sentences, check them against this. A recursive resolver asks questions on the client's behalf and keeps chasing referrals until it has an address. An authoritative nameserver answers only for the zones it actually holds, and never chases anything on anyone else's behalf. Use this to check your own wording rather than to replace it. A sentence that only restates the servers' names, without naming who asks on whose behalf, does not demonstrate the distinction.

## Independent Practice

**Task 1.** Write a numbered walkthrough for a lookup of a name the lesson has not used — pick a plain `.org` or `.de` domain. For each step, state who is asked and what comes back.

Check your own work against these criteria before moving on:
- At least four steps.
- Every reply before the last one is a referral, never an address.
- The root server's reply points at a TLD server only, not at anything more specific.

**Task 2.** Here are two fresh symptom reports. For each one, decide whether it describes a resolution failure or a connection failure, and quote the specific detail that decides it. Then write one sentence on why the order of the two phases makes that detail decisive.

- Report A: a teammate's laptop shows "server not found" within half a second of trying an internal tool's hostname, on a network where the same tool works for everyone else.
- Report B: a customer reports that a page loads its address quickly according to their browser's own diagnostics, then sits blank for over a minute before timing out.

"It was slow" is never the clue in either report — look for whether an address was produced at all.

## Summary

Two claims carry the rest of this course. No single participant in a DNS lookup holds the whole answer: each level knows only enough to point at the next one. And resolution always finishes, one way or another, before any connection attempt begins.

The five participants, in contact order: stub resolver, recursive resolver, root server, TLD server, authoritative nameserver.

## Next Lesson

Notice what this lesson glossed over: the authoritative nameserver's final reply was described only as "the address." What it actually returns is a record of a particular type, and a single name can hold several different records at once, not only one.

The next lesson opens up what those records are and which one answers which kind of question.
