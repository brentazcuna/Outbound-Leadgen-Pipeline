# Pasted post data — 2026-08-12

Dump raw LinkedIn post data here. I parse this file; nothing else reads it.

## Format

One record per `@@@` line. Everything after `text:` runs until the next `@@@`,
so **paste post text exactly as copied** — newlines, emoji, hashtags, links, all
fine. No escaping, no quoting, no cleanup.

**Leave any field blank rather than guessing.** A blank is data ("not found");
a guess is contamination I can't detect later.

## What matters most

Priority order, because this is the whole reason we're doing it:

| Field | Why |
|---|---|
| **`headline`** | **The single most valuable one.** F1 is 20 of 80 rubric points and reads off headline. It's also what `tier_of()` classifies. |
| **`employer`** | Separates district staff (F1~20) from consultants and vendors (F1~4). |
| **`location`** | The non-US auto-skip. City/state or "United States" is enough. |
| `url` | Dedup key. Paste the address bar. |
| `author` | Display name. |
| `text` | Useful, but **lowest priority** — I can already get text from the actor for most of these. |

**If you're getting tired, drop `text` and keep the top three.** A record with
headline + employer + location and no text is worth more to me than the reverse.

## Volume

**~25-30 records is plenty.** Past that you're buying precision the scoring
model's ~16.7% flip rate will eat anyway. Stop whenever — a partial file is
fine and I'll bound whatever's here honestly.

---

## Worked example — this is what a good record looks like

@@@
url: https://www.linkedin.com/posts/clarice-jackson-activity-example
author: Clarice Jackson
headline: Founder of Voice Advocacy Center and Black Literacy Matters, Dyslexia Consultant, Structured Literacy & Special Education Advocate
employer: Voice Advocacy Center
location:
text:
Too many well-meaning "reading programs" are missing the mark.
Handing a book to a child—or even reading it aloud to them—is not a solution to the literacy crisis.

🧠 According to cognitive science and the Science of Reading, children don't become proficient readers by exposure alone.

#ScienceOfReading #StructuredLiteracy

---

**Note the blank `location:`** — that's correct. We never found her location,
and leaving it empty is the honest record. That one blank is also exactly the
gap that killed both candidate actors.

Delete this example block once you've started, or leave it — I skip any record
whose url contains `example`.

---

## Your records — paste below this line

@@@
url: https://www.linkedin.com/posts/alliedhub-drexel_scienceofreading-structuredliteracy-implementationscience-activity-7492686221396283394-IThS
author:ALLIED Hub
headline:Brighter Futures Through Literacy Science
employer: its a company
location:Philadelphia , PA
text:𝗜𝗺𝗽𝗹𝗲𝗺𝗲𝗻𝘁𝗮𝘁𝗶𝗼𝗻 𝘀𝘁𝗮𝗿𝘁𝘀 𝘄𝗶𝘁𝗵 𝘂𝗻𝗱𝗲𝗿𝘀𝘁𝗮𝗻𝗱𝗶𝗻𝗴, 𝗻𝗼𝘁 𝗯𝘂𝘆-𝗶𝗻.

A question raised during one of our recent sessions continues to resonate:

"𝙃𝙤𝙬 𝙙𝙤 𝙬𝙚 𝙜𝙚𝙩 𝙩𝙚𝙖𝙘𝙝𝙚𝙧𝙨 𝙩𝙤 𝙗𝙪𝙮 𝙞𝙣 𝙩𝙤 𝙩𝙝𝙚 𝙘𝙤𝙣𝙘𝙚𝙥𝙩 𝙤𝙛 𝙎𝙩𝙧𝙪𝙘𝙩𝙪𝙧𝙚𝙙 𝙇𝙞𝙩𝙚𝙧𝙖𝙘𝙮?" – 𝘼𝙢𝙮 𝙎.

When educators have opportunities to explore the research, ask questions, collaborate with colleagues, and see evidence-based practices making a difference for students, confidence grows.

Educators need inclusion more than convincing.

Several Structured Literacy Toolkit Trainings are still ahead, and 𝗿𝗲𝗴𝗶𝘀𝘁𝗿𝗮𝘁𝗶𝗼𝗻 𝗿𝗲𝗺𝗮𝗶𝗻𝘀 𝗼𝗽𝗲𝗻: https://lnkd.in/eUErsHy9

#ScienceOfReading #StructuredLiteracy #ImplementationScience #LiteracyLeadership #ProfessionalLearning


@@@
url: https://www.linkedin.com/in/brett-tingley-00a26480/?lipi=urn%3Ali%3Apage%3Ad_flagship3_detail_base%3BtJM97zDRQ5%2BeXgbaRZcOpA%3D%3D
author: brett-tingley
headline: Literacy Advocate
employer: Experience
President

Parents For Reading Justice

2021 – Present

President

Our Dyslexic Children

Jun 2017 - Present · 9 yrs 3 mos

Columbus, Ohio

Thumbnail for asset.JPG
asset.JPG

UAKid logo
President

UAKid

Aug 2010 - Present · 16 yrs 1 mo

Upper Arlington, OH
location: Columbus, Ohio, United States
text: 🚨 NEW EPISODE ALERT 🚨

What happens when you audit every college of education in an entire state?

Chancellor Mike Duffey joins us on the pod to break down Ohio’s landmark audit — and why it matters for every kid learning to read in this state.

No more looking away. Accountability is here. 🎧 

New episode live now: https://lnkd.in/gBfRc-8c

#LiteracyNowTogether #ScienceOfReading
NCTQ MM
The Reading League
International Dyslexia Association
Office of Ohio Governor Mike DeWine
Ohio Department of Higher Education
FULCRUM
Kareem Weaver


@@@
url:https://www.linkedin.com/in/nicole-conrad-literacylabsmu/
author: Nicole Conrad
headline: Psychology Professor & Associate Dean of Science - Curriculum & Programs (Acting) and  Former Department Chairperson at Saint Mary’s University
employer: Experience
Saint Mary's University logo
Saint Mary's University

21 yrs 2 mos

Associate Dean of Science - Curriculum & Programs

Contract Full-time

Sep 2025 - Present · 1 yr

Canada · On-site

Professor & Department Chairperson

Sep 2019 - Sep 2025 · 6 yrs 1 mo

Halifax, Nova Scotia, Canada

Associate Professor

Sep 2009 - Aug 2019 · 10 yrs

Halifax, Nova Scotia, Canada

Assistant Professor

Jul 2005 - Aug 2009 · 4 yrs 2 mos

Halifax, Nova Scotia, Canada

Texas A&M University logo
Visiting Research Scholar

Texas A&M University

Jan 2012 - May 2012 · 5 mos

Texas, United States

 Education, Research and +3 skills

Brandon University logo
Assistant Professor

Brandon University

2003 – 2005
location: Halifax, Nova Scotia, Canada


text: I will be presenting new research at ResearchED Canada 🇨🇦 🍁 that examines effective supports and resources to help children learn the skills needed to become efficient readers, as well as evidence-based recommendations to support more equitable outcomes.  There are also some exciting keynote speakers. You can learn more and register for the event here: https://lnkd.in/gaDTWKx7 #scienceofreading #scienceoflearning


@@@
url:  https://www.linkedin.com/posts/clarice-jackson-78487a6b_scienceofreading-readingisjustice-structuredliteracy-share-7491678918417203200-zxZU/
author: Clarice Jackson
headline: Founder of Voice Advocacy Center and Black Literacy Matters, NAACP National Resolution on Dyslexia Author,Dyslexia Consultant, Structured Literacy&Special Education Advocate and Educational Freedom Activist
employer: Experience
Founder and CEO of The Institute for Black Literacy and The Black Literacy Matters Conference

Institute for Black Literacy · Full-time

Feb 2022 - Present · 4 yrs 7 mos

Omaha, Nebraska, United States · Hybrid

Founder and CEO 

Voice Advocacy Center · Full-time

2012 – Present

Omaha, NE

Our Mission​
To assist children and adults who struggle to read, write, and spell due to dyslexia or other related reading disorders and to give families of children who receive special education services (learning, emotional, physical, and mental) an “informed voice” and resource in their child’s individual education program.… more

Thumbnail for Voice Advocacy Center/Decoding Dyslexia NE Parade Participants
Thumbnail for African American Dyslexia Awareness Day Mayor Proclamation!
Thumbnail for Decoding Dyslexia NE -Dyslexia Awareness Month Balloon Release  Picture October 2013
Thumbnail for Parents Rights and Responsibilities in Special Education Workshop
President/State Leader

Decoding Dyslexia- NE

2013 – Present

Omaha, NE

State of Nebraska logo
Commissioner of African American Affairs

State of Nebraska

Jul 2021 - Present · 5 yrs 2 mos

Learning Community of Douglas and Sarpy Counties logo
Councilwoman

Learning Community of Douglas and Sarpy Counties

Aug 2020 - Jan 2023 · 2 yrs 6 mos
location: Omaha, Nebraska, United States
text: Too many well-meaning "reading programs" are missing the mark.
Handing a book to a child—or even reading it aloud to them—is not a solution to the literacy crisis. When a child is reading below basic or struggling due to dyslexia, their brain needs structured, explicit, and systematic instruction in phonemic awareness, decoding, fluency, vocabulary, and comprehension.

Let’s be clear: being read to is a nurturing and valuable experience. But learning to read is a neurological process that requires intentional, evidence-based instruction.
🧠 According to cognitive science and the Science of Reading, children don’t become proficient readers by exposure alone. They need direct teaching of how written language works.
👉🏾If a child cannot decode words independently, no amount of storytime will teach them to read. We must stop confusing access to books with access to literacy.
Programs must be designed to move children from:

being read to →

learning to read →

reading to learn.

Anything less is a band-aid on a hemorrhage.

#ScienceOfReading #ReadingIsJustice #StructuredLiteracy #ReadingCrisis #BeyondBooks #DecodingMatters



@@@
url:
author:
headline:
employer:
location:
text:




@@@
url:
author:
headline:
employer:
location:
text:




@@@
url:
author:
headline:
employer:
location:
text:




@@@
url:
author:
headline:
employer:
location:
text:




@@@
url:
author:
headline:
employer:
location:
text:




@@@
url:
author:
headline:
employer:
location:
text:






@@@
url:
author:
headline:
employer:
location:
text:






@@@
url:
author:
headline:
employer:
location:
text:





@@@
url:
author:
headline:
employer:
location:
text:





@@@
url:
author:
headline:
employer:
location:
text:






@@@
url:
author:
headline:
employer:
location:
text:<!-- Copy the block above as many times as you need. -->
