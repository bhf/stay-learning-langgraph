# Record Types and What dig Shows You

By the end of this lesson you will be able to:
- State what each of the A, AAAA, CNAME, MX, NS and TXT record types holds
- Explain why one domain name can return several different addresses, or a name instead of an address
- Execute dig or nslookup to request a specified record type for a given domain
- Select the record type needed for a stated service-configuration task
- Differentiate a dig answer that resolves through a CNAME chain from one that returns an A record directly

## Introduction

In *From Typed Name to IP Address: Following One Query* (m01-l01), you followed a lookup from the stub resolver, through the recursive resolver, past the root and TLD servers. It ended at the authoritative nameserver for the zone. The trail stopped at the moment the authoritative nameserver was about to answer. This lesson opens that answer.

You will see that "the answer" is not a single fixed thing. It depends on what was asked for, and a name can hold several different kinds of answer at once. By the end you will be running the tool that asks these questions yourself, on real domains, not reading about someone else running it.

## Motivation

Ask most people what a domain name resolves to and you get a reasonable answer: one name, one IP address, fixed until someone changes it. It matches how a phone book works, and it matches everyday experience of typing a name into a browser and getting a page. There is nothing careless about believing it.

Two things break it immediately.

Look up a busy site's address and you can get three IP addresses back, not one. Look it up again a minute later and the three addresses might come back in a different order. Look up a different kind of name, and instead of an address you get another name.

None of this fits "one name, one fixed address." A retailer's DNS holds records for a web host, a mail provider, a CDN subdomain, and a certificate check, and none of them is answered the same way. Neither observation gets resolved yet. The rest of this lesson explains both. By the end, you will be able to choose the right record for a deployment task instead of guessing at one.

## Theory: The record-set model and the six types

A domain does not hold one answer. It holds a set of answers, indexed by what is being asked.

Each individual answer is a **resource record**: one stored fact about a name, such as "this name has this IPv4 address" or "mail for this name goes here." A **record type** labels what kind of fact a resource record states — an address, a mail destination, a block of text. All the records of every type held for one name form its **record set**.

A query does not ask "what is this name?" It asks "what type of record does this name hold?" That distinction is why one lookup for `orbitfoods.com` can come back with an address, while a different lookup for the same name comes back with a mail destination. Same name, different question, different record type.

Six record types cover what you will meet in this course:

| Type | Holds |
|---|---|
| A | An IPv4 address |
| AAAA | An IPv6 address |
| CNAME | Another domain name |
| MX | A mail exchanger hostname with a priority number |
| NS | A nameserver for the zone |
| TXT | Arbitrary text |

Different software queries different types. Browsers and other clients ask for A and AAAA records because they need an address to connect to. Software sending mail asks for MX records, because it needs to know which server accepts mail for the domain — not which server serves its web pages. Resolvers ask for NS records to find the next nameserver in a delegation, the same delegation you followed in m01-l01. Third parties verifying ownership — a certificate issuer, for instance — ask for TXT records, because a domain owner can publish an arbitrary string there and nowhere else.

That division answers the multiple-addresses observation from the motivation section. A name's record set can hold several A records at once, one per server capable of answering. A resolver can return them in a different order on each lookup, so different clients land on different servers without any of them being wrong. Spreading requests across several servers this way is called **round-robin DNS**.

It also answers the second observation. A **CNAME record** does not hold an address at all — it holds another domain name. When a query returns a CNAME, the answer is an instruction: look again, this time for the name on the right. What that second lookup returns is covered in the next section; for now, hold onto the shape of the idea. A name can own an address, or it can own an alias to a name that does.

The diagram below shows the shift this section makes: a query is not "what is this name," it is "which type, for this name."

```mermaid
flowchart TD
    accTitle: One name, several record types
    accDescr: orbitfoods.com owns records of several types; a query names which type it wants, and only that type is returned.
    Q["Query: type + name"] --> N["orbitfoods.com"]
    N --> A["A: address"]
    N --> MX["MX: mail host"]
    N --> TXT["TXT: text value"]
```

## Theory: Reading a dig answer

Typing a domain into a browser hides all of this. To see a record set directly, you need a tool that asks a specific question and shows you the raw answer. That tool is **dig**, a command-line utility that queries DNS and prints the result.

The command shape puts the domain first and the record type second: `dig wikipedia.org MX`. If you only have `nslookup` available, the equivalent is `nslookup -type=MX wikipedia.org`. Both ask the same question of the same resolver and return the same information, formatted differently. This lesson treats the two as interchangeable.

Run `dig`, and most of what scrolls past is not the answer. The header, the flags, and the echoed question are bookkeeping. The part worth reading is the block labelled `ANSWER SECTION`; ignore everything else for now, including the statistics line at the bottom.

One line in the answer section reads, left to right, as five columns:

1. **Owner name** — which name this record belongs to.
2. **A number** — how many seconds this record may be cached. m03 takes this up in full; for now, note only that it exists and that it is measured in seconds.
3. **Class**, almost always `IN` for internet.
4. **Type** — the record type you queried, or one it led to.
5. **Value** — the content: an address, a hostname, a priority and a hostname, or text, depending on the type.

That ordering matters for the CNAME case. When the first answer line is a CNAME, its value is a second name, and the line beneath it is an A record. That record's owner name is the *target* of the CNAME, not the name you queried. The name you asked about has no address record of its own. The resolver had to ask a second question, for the target name, to produce the address you see.

One more thing worth knowing before you run anything: `dig +short` exists. It strips out everything described above — owner name, cache lifetime, class — down to bare values. It is faster to read once you know what it is hiding. For this lesson, run `dig` without it, so the columns above are visible.

```mermaid
flowchart TD
    accTitle: A CNAME answer leaves the queried name without an address
    accDescr: A query for assets.orbitfoods.com returns a CNAME pointing at a target name; the actual A record belongs to that target, not to the queried name.
    Q["Query: assets.orbitfoods.com"] --> C["CNAME: points to target"]
    C --> A["A record: owned by target"]
```

## Example

### Asking wikipedia.org for only its MX records

Run:

```text
dig wikipedia.org MX
```

Work through it in order:

1. The domain comes first and the type second, because `dig` reads its arguments as "look up this name" then "as this type" — reversing them asks a different, invalid question.
2. Scroll past the header, the flags, and the echoed question. Find the block starting `;; ANSWER SECTION:`.
3. Read one line left to right: owner name, cache lifetime, `IN`, type, value. For an MX record, the value is two things at once — a priority number, then a mail host name.
4. Split that value: a lower priority number means mail servers try that host first.
5. Run `nslookup -type=MX wikipedia.org` and check the same priority-and-hostname pair appears, formatted differently.

Locating and reading the answer section, column by column, is a skill the type table alone does not give you. The table tells you what an MX record holds; running the command and finding the right five values on the line is a separate step, and the one people skip.

### Two answers for two orbitfoods names

**Case one: `assets.orbitfoods.com`**

```text
;; ANSWER SECTION:
assets.orbitfoods.com.   300   IN   CNAME   cdn.fastedge.example.
cdn.fastedge.example.    60    IN   A       203.0.113.44
```

**Case two: `www.orbitfoods.com`**

```text
;; ANSWER SECTION:
www.orbitfoods.com.      300   IN   A       198.51.100.10
```

The only thing that varies between these two is whether the queried name owns an address record directly, or only an alias to a name that does. Everything else — the tool, the columns, their order — is identical.

In case one, `assets.orbitfoods.com` owns no A record. The address `203.0.113.44` belongs to `cdn.fastedge.example`, and the resolver needed two lookups to reach it. In case two, `www.orbitfoods.com` owns the A record outright, and one lookup is enough. Nothing in the output announces this difference in words. You have to read the owner name on each line to see it.

### An A record holding the mail provider's server address

Suppose orbitfoods.com's mail is hosted by a third-party provider, and someone publishes the mail server's address like this:

```text
;; ANSWER SECTION:
orbitfoods.com.   300   IN   A   192.0.2.77
```

This looks plausible — the address is correct, and it points at the mail provider's server. It fails anyway. Software sending mail queries MX, never A, so it never looks at this record. An A record also has no field for priority, so even a mail client that stumbled onto it would not know how to rank it against another mail server. The record type has to match what the querying software actually asks for, not what the value happens to describe.

## Guided Practice

Work through these on a real terminal, against real domains. A made-up domain name returns nothing, and you will end up doubting your typing instead of learning what an empty answer means.

**1. Multiple A records and round-robin DNS**

Predict: will `github.com` return one A record or several?

Run:
```text
dig github.com A
```
or
```text
nslookup -type=A github.com
```

Run it two more times and watch the order of the addresses in the answer section. If it changes between runs, you have watched round-robin DNS in action: several A records in one set, served in varying order so that different clients land on different servers.

**2. AAAA, and the empty case**

Predict, then run `dig wikipedia.org AAAA` — Wikipedia serves over IPv6, so expect a line back.

Then run `dig example.com AAAA`. If the answer section comes back empty, that is not an error. It means this name has no AAAA record, not that the command failed. Whether an absent record is a problem, and how a resolver ends up unable to reach a server at all, are questions for m03.

**3. NS records and the delegation you already followed**

Run `dig wikipedia.org NS` or `nslookup -type=NS wikipedia.org`. The names in the answer section are the nameservers the TLD server referred you to in m01-l01 — the same delegation, visible directly this time instead of inferred from a trace.

Before moving on, without looking back at the table: say, for each of A, AAAA, CNAME, MX, NS and TXT, what kind of value it holds.

## Independent Practice

**Task 1.** For each job below, name the record type orbitfoods.com would need, and the kind of value it would hold.

a. Point the bare domain `orbitfoods.com` at a new web hosting provider.
b. Hand mail for `orbitfoods.com` off to a hosted mail provider.
c. Publish a string a certificate issuer gave orbitfoods.com, to prove they control the domain.

**Task 2.** Two answer sections follow, from domains you have not seen before. For each, state: does the queried name own an address record; which name does the returned address actually belong to; and how many lookups did the resolver need to reach that address.

```text
;; ANSWER SECTION:
shop.northgale.example.    300   IN   CNAME   edge9.deliverynet.example.
edge9.deliverynet.example. 60    IN   A       203.0.113.201
```

```text
;; ANSWER SECTION:
api.northgale.example.     300   IN   A       198.51.100.55
```

Work out your answers before reading on.

---

**Answers.** Task 1: (a) A record, holding the new host's IPv4 address (AAAA also acceptable if IPv6 is in use). (b) MX record, holding the mail provider's mail exchanger hostname and a priority number. (c) TXT record, holding the issuer's string as arbitrary text.

Task 2: first answer — `shop.northgale.example` owns no A record; the address belongs to `edge9.deliverynet.example`; the resolver needed two lookups. Second answer — `api.northgale.example` owns its A record directly; the address belongs to that same name; one lookup was enough.

## Reflection

Go back to the belief this lesson opened with: a domain name maps to exactly one fixed IP address, permanently. Rewrite it as a sentence that survives everything you have seen. A version that passes has to allow for a name owning several addresses, and for their order changing between lookups. It also has to allow for the answer being another name rather than an address.

## Summary

Two things carry forward from this lesson. First, the type table: A holds an IPv4 address, AAAA an IPv6 address, CNAME another domain name. MX holds a mail exchanger hostname with a priority, NS a nameserver for the zone, TXT arbitrary text. Second, a three-step habit for reading any dig output: name the type in the command, find the answer section, and check which name owns the value on each line.

## Next Lesson

Every answer line you read in this lesson carried a number in its second column, and each time, this lesson set it aside. That number is how many seconds the record may be cached — and it decides who is still holding an old answer after you change a record, and for how long. That is where the next lesson picks up.
