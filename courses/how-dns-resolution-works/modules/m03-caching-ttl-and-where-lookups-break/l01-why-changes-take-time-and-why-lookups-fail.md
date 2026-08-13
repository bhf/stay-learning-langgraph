# Why Changes Take Time and Why Lookups Fail

By the end of this lesson you will be able to:
- Explain how the TTL on a record controls how long each caching layer keeps it
- Predict when an edited record will be visible to every client, given a TTL and the caches holding the old value
- Distinguish a cached answer from an authoritative answer in dig output
- Diagnose which link in the resolution chain a failed lookup broke at, using dig output
- Recommend the next diagnostic step for a reported 'the site is down' ticket and defend it against one alternative

## Introduction

Lesson m01-l01, *From Typed Name to IP Address: Following One Query*, gave you the walk: stub resolver to recursive resolver to root server to TLD server to authoritative nameserver. Lesson m02-l01, *Record Types and What dig Shows You*, gave you the records that walk turns up and the dig output that shows them. This lesson does not add a single new stop to that walk.

It adds two things that happen on top of it: copies of an answer get kept around, and sometimes the walk fails to complete. Both are things you have probably already met at work, usually as a question nobody could answer cleanly at the time.

The first question: you changed a record five minutes ago. When is that change live for everyone? The second: a lookup just failed — where exactly did it break, and does that mean the web server is down? Everything below answers one of those two questions. Keep track of which half you are in.

## When "Saved" Doesn't Mean "Live"

Picture yourself updating the orbitfoods.com control panel at 09:00 on Monday. You change the www A record to point at the new host, refresh your own browser, and watch the new site load. As far as you can tell, the change is live.

A colleague in a different office refreshes the same page ten minutes later and gets the old site. You call the migration a five-minute job. It runs, in practice, for most of the day, because the belief behind your five-minute estimate — a saved change is a live change — is wrong.

Second scene, same week. A ticket lands: "portal.acme-supplies.com is down." You open it in your own browser and it loads fine. The reflex is to answer "must be a fluke" or to reach for the reporter's machine, because if the name did not resolve, the server must be down. That reflex is also wrong. By the end of this lesson you will have three separate failures that produce exactly that symptom, each with a perfectly healthy server sitting behind it.

## Countdowns, Not Switches

A record's TTL is not a countdown that ticks somewhere in the middle of the internet. It is an instruction attached to the record itself: "you may keep and serve this copy for this many seconds before fetching it again." Every holder of a copy reads that instruction and starts its own countdown, from its own fetch.

That kills a tempting mental model. There is no single shared timer that starts when a record is published and ends when every copy is stale. There is one timer per holder, and each one starts at a different moment: whenever that holder happened to fetch the record.

Three of those holders matter here, and you have met one of them already: each is a cache layer with its own DNS cache. The browser keeps one. The operating system keeps one behind the stub resolver from m01-l01. The recursive resolver keeps one too, serving other clients from the same copy.

This is why most lookups never reach the root server at all, even though m01-l01 described a full walk from stub resolver to root to TLD to authoritative nameserver. A lookup only makes that walk when every layer that might hold a copy has an empty or expired one. Most of the time, some layer along the way is still inside its TTL window, and the walk stops there.

The following diagram shows how a lookup checks each cache layer in turn before it ever reaches the authoritative nameserver.

```mermaid
flowchart TD
    accTitle: Three cache layers checked before the authoritative nameserver
    accDescr: A lookup checks the browser cache, then the OS cache, then the resolver cache, stopping at the first unexpired copy; only if all three have expired does it reach the authoritative nameserver.
    A[Browser cache] -->|expired| B[OS cache]
    B -->|expired| C[Resolver cache]
    C -->|expired| D[Authoritative nameserver]
    A -->|unexpired| E[Answer returned]
    B -->|unexpired| E
    C -->|unexpired| E
```

Now apply that to an edit. You change the record at the authoritative nameserver. That edit cannot reach into every cache that already holds the old value and correct it. Nothing restarts the countdown at the moment you save; each holder is still running its own timer, started at its own fetch, from before your edit existed. The change is universal only once the last of those timers — the longest-lived surviving copy — reaches cache expiry. That gap between your edit and universal visibility is propagation delay, and it is a direct consequence of caches you cannot reach, not a flaw in the system.

## Where the Answer Came From, and Where It Broke

dig output already gave you the TTL column in m02-l01. It gives you one more signal for where an answer came from: the authoritative answer flag (aa), in the flags line. That flag is present only when the server answering you holds the zone itself, not a cached copy of it.

Put the two signals together. An authoritative server's answer carries aa and a TTL that matches the published value, unchanged if you ask again a second later. It is reading straight from the zone, not counting down anything. A cached answer carries no aa and a TTL that is lower than published and falling. The resolver holding it is counting down its own copy, the one it fetched earlier.

Either signal alone is weak evidence. A TTL that happens to match the published value could be a coincidence of timing. A missing aa could, in principle, be a formatting quirk of a particular server. Together, a falling TTL and a missing aa are conclusive: you are looking at a cache layer's copy, not the source.

Provenance tells you where an answer came from. It does not yet tell you why a lookup failed to produce any answer at all. There is more than one way for that to happen along the chain from m01-l01.

The first way: the zone genuinely does not contain the name. The authoritative nameserver answers, correctly, that there is no such record — this is NXDOMAIN, and it has two ordinary causes. Either the name was never published anywhere, or it was published into the wrong zone. That second case looks like a name under a delegated subdomain, but it was added to the parent zone instead, where the delegation never looks.

The second way: a referral points at a nameserver that never answers. The recursive resolver reaches the right level, gets told "ask this nameserver next," and that nameserver does not reply. Nothing at the delegated zone level is configured to answer; the delegation is broken.

The third way: a cache is still handing out an address that used to be correct. This is a stale answer — not wrong when it was fetched, but no longer true, and the cache does not know that until its TTL expires.

The diagram below lays out the three places a lookup can stop, and which of them ever touches the destination server.

```mermaid
flowchart TD
    accTitle: Three points where a lookup can stop
    accDescr: A lookup can stop at the zone not containing the name, a referral to a nameserver that never answers, or a cache serving a stale address; only the referral failure touches server infrastructure, and none touch the web host itself.
    A[Query sent] --> B{Name in zone?}
    B -->|no| C[NXDOMAIN]
    B -->|yes| D{Referral answers?}
    D -->|no| E[Broken delegation]
    D -->|yes| F{Cache still fresh?}
    F -->|no, stale| G[Stale answer]
    F -->|yes| H[Correct answer]
```

Here is the point the ticket queue needs: in the second and third of those three failures, the web host can be answering perfectly well on its actual IP address. The failure sits in the referral or the cache, not at the server the visitor is trying to reach. Only the first failure, NXDOMAIN for a name that was never published, says anything at all about whether a server exists behind the name.

## Seeing the Arithmetic and the Evidence

Three examples now do what the theory could only assert: an actual propagation calculation, two dig outputs read side by side, and a failure that has nothing to do with the web host.

### When Is the New Address Live Everywhere?

orbitfoods.com's www A record is edited at 09:00 on Monday. The TTL on that record is 86400 seconds, one day. Two office resolvers already hold the old value, fetched at different times. When is the new address live for every one of them?

1. **Fix the facts.** The edit happens at 09:00 Monday. The TTL is 86400 seconds — 24 hours. Nothing about the edit itself changes any resolver's clock.
2. **Note each holder's fetch time.** Resolver A last fetched the record at 08:55 Monday, five minutes before the edit. Resolver B last fetched it at 02:00 Monday, seven hours before the edit.
3. **Add the TTL to each fetch time, never to the edit time.** Resolver A's copy expires at 08:55 plus 24 hours: 08:55 Tuesday. Resolver B's copy expires at 02:00 plus 24 hours: 02:00 Tuesday. The edit time does not appear in either calculation, because neither resolver's countdown started there.
4. **Take the later expiry as the last possible old answer.** Resolver A expires later, at 08:55 Tuesday, so that is the last moment either resolver could still hand out the old address. Before that moment, at least one of them can still be serving stale data.
5. **Test a specific time: 13:00 Monday.** Both resolver A (expires Tuesday 08:55) and resolver B (expires Tuesday 02:00) are still serving the old address; neither countdown has run out. A third resolver, one that first fetched at 09:30 Monday — after the edit — already holds the new address. At 13:00 Monday, three offices querying at the same moment can get two different answers, and all three are behaving exactly as designed.

The timeline below places the two fetches, the edit, and the two expiries on one axis, so you can see which moment actually sets the deadline.

```mermaid
timeline
    title Propagation of the orbitfoods.com www record
    accTitle: Timeline of fetch times, edit, and expiries
    accDescr: Resolver B fetches at 02:00, resolver A at 08:55, the record is edited at 09:00, and the two resolvers' copies expire a full day after their own fetch, not after the edit.
    02:00 Monday : Resolver B fetches old value
    08:55 Monday : Resolver A fetches old value
    09:00 Monday : Record edited
    02:00 Tuesday : Resolver B copy expires
    08:55 Tuesday : Resolver A copy expires
```

### The Same Answer, From Two Different Places

Same domain, same record, same value — orbitfoods.com's www A record, still pointing at the (by now fully propagated) new host. Two dig runs, a minute apart, from two different places.

**Asked at the authoritative nameserver:**
```text
;; flags: qr aa rd; QUERY: 1, ANSWER: 1
www.orbitfoods.com.  3600  IN  A  203.0.113.50
```
The flags line carries `aa`. The TTL reads 3600, matching the published value exactly. Ask again ten seconds later and it still reads 3600 — nothing is counting down, because this server holds the zone.

**Asked at the office resolver:**
```text
;; flags: qr rd ra; QUERY: 1, ANSWER: 1
www.orbitfoods.com.  2384  IN  A  203.0.113.50
```
No `aa`. The TTL reads 2384, already lower than published. Ask again ten seconds later and it reads 2374 — ten lower, because this resolver is counting down a copy it fetched earlier and has not fetched again.

The name is identical. The value is identical. The record type is identical. The only things that differ are the flags line and the TTL column, and that difference is the whole answer to "where did this come from."

### Blaming the Web Server for an NXDOMAIN

A ticket arrives: "portal.acme-supplies.com won't load, NXDOMAIN." The instinct is to check whether the server behind portal.acme-supplies.com is up, maybe restart it, maybe escalate to whoever owns that box.

```text
$ dig portal.acme-supplies.com
;; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 4021
;; QUESTION SECTION:
;;portal.acme-supplies.com.     IN      A
;; AUTHORITY SECTION:
acme-supplies.com.  3600  IN  SOA  ns1.acme-supplies.com. admin.acme-supplies.com. ...
```

**Why this is not a server problem:** the status line reads NXDOMAIN, returned by the authoritative nameserver for acme-supplies.com itself. That server is not failing to answer — it is answering correctly that no record named `portal` exists in its zone. If you separately query the same nameserver for the bare domain, or for a name you know is published, it answers fine. The host behind wherever `portal` was supposed to point could be running perfectly. The failure is upstream of it, in the zone, because the name was never published there at all.

## Guided Practice: Tracing a Broken Delegation

You have run dig plenty of times by now, always asking one resolver for one answer. `dig +trace` does something different. It makes your own machine walk the m01-l01 chain itself, printing every referral as it goes: root, then TLD, then authoritative nameserver. Your usual resolver normally does that walk silently on your behalf; this command makes it visible.

Run it now, against a real domain:

```text
$ dig +trace wikipedia.org
```

Watch the referrals scroll past: a line for the root servers, a line for the `.org` TLD servers, and finally a line from a nameserver that answers with `aa` set. Find that last line. That is where your answer actually came from.

Now the paper case. orbitfoods.com is mid-migration, and a colleague runs `dig +trace www.orbitfoods.com` on a machine that has never cached anything for that name. The trace shows the walk reaching a referral to `ns1.orbitfoods-dns.net`, and then nothing: no further lines, no answer section, no error message, only a query that never gets a reply.

Before reading on, answer two questions for yourself. Which link in the chain stopped? And is there anything in this trace that says the web server is unhealthy?

Here is the reading. The referral was received and pointed at ns1.orbitfoods-dns.net. That nameserver never answered. The chain broke at the delegation step, between the referral and the nameserver it named: a broken delegation. Nothing in this trace touches the web server at all — the walk never got far enough to ask it anything, because it never got an address to ask.

One more, shorter check. You ran `dig +trace wikipedia.org` a moment ago and read a TTL off the final answer. If you repeat that exact query right now, what will the TTL column read? Predict it, then run the query again and check. If your second run went through your resolver's cache rather than repeating the full trace, you should see a lower number. That is the countdown you read about above, happening in front of you.

## Independent Practice: The One-Office Ticket

A ticket lands, cold: "our site is down." A few users report it. Most don't. The affected ones are all in one office. A teammate is already reaching for a web server restart.

Before they touch anything, write three things:

1. The single next diagnostic step you would take.
2. The alternative you are rejecting — name it specifically, not merely "doing nothing."
3. What your step would rule in or out, and why the one-office pattern is the evidence that matters here.

You are not being marked on which step you pick. You are being marked on part three. Does your step actually use the fact that this is one office, not the whole customer base, to narrow down where the failure sits?

**A short key, after you've written your answer:** two steps are defensible here. Querying the authoritative nameservers directly with dig, and comparing that answer against what the office's own resolver returns, settles whether the office resolver is holding something stale or wrong. A one-office pattern is exactly what a single resolver's bad cache looks like. Reading the TTL and value the office resolver is currently serving settles the same question from the other direction, by catching a stale answer in the act. Restarting the web server settles nothing here, because the one-office pattern already points at a single resolver, not at the server every other office reaches successfully.

## Reflection

Write the sentence you would have said last week about how long a DNS change takes to go live. Now write what you'd add to it, in one sentence.

Of the three failure points in this lesson — the zone never containing the name, a broken delegation, or a stale cached answer — which would you check first on your own systems, and why that one?

## Summary

Two claims and one habit, and they cover the whole detour from m01-l01 and m02-l01 into what happens once the walk is done and the records are in place.

First claim: a TTL is a per-holder countdown, and it starts at that holder's own fetch, never at the moment you edit the record. That is why a change takes time to reach everyone, and why two clients asking at the same moment can get two different answers without anything being broken.

Second claim: a failed lookup names a link in the chain, not a server. NXDOMAIN names the zone, a broken delegation names the referral, and a stale answer names a cache. Only one of the three has anything to do with whether the destination server is healthy.

The habit that follows from both: before you touch the endpoint, compare what the authoritative nameservers say against what the affected client's resolver says. That single comparison tells you whether you are looking at a record problem, a delegation problem, or a cache problem, before you spend any time on the server itself.

m01-l01, *From Typed Name to IP Address: Following One Query*, gave you the walk. m02-l01, *Record Types and What dig Shows You*, gave you the records and the tool. Together with this lesson, you now have what you need to read a DNS failure instead of guessing at it.
