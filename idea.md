"""
LedgerFlow – Voice-First Business Management for Indian Retailers
THE PROBLEM & MARKET OPPORTUNITY
India has 7.92 crore unincorporated non-agricultural establishments, including
approximately 2.42 crore trade establishments, according to MoSPI's ASUSE 2025. Yet
only 39.4% of these establishments reported using the internet, and just 2.7% of
own-account enterprises used computers for business purposes. This highlights the
gap between business needs and technology adoption.
Consider a grocery wholesaler managing thousands of products, multiple firms,
employees, suppliers and hundreds of daily transactions. The business flow involves
purchasing stock, recording inventory, selling goods, managing cash and credit,
collecting payments and reconciling accounts. Much of this is maintained across
handwritten registers, making information difficult to access and reconcile,
especially during busy hours.
WHO FACES IT
Traditional wholesalers and medium-sized retailers, particularly in Tier 2 and Tier
3 cities, often understand their business operations but struggle with typing,
accounting software and complex digital workflows. The problem occurs every day,
across sales, purchases, payments and inventory management.
OUR SOLUTION & PRODUCT WORKFLOW
LedgerFlow is a voice-first business assistant. A shopkeeper can say, "Ram Agarwal
ko 50 kilo chana dal, 82 rupaye kilo, udhaar par becha." It identifies the
customer, product, quantity, rate and transaction type, calculates ₹4,100 and
displays the items for confirmation.
It supports multiple customer transactions that can be paused and resumed,
voice-based corrections, product registration through photographs, multiple firms
and staff permissions. Owners can manage sales, purchases, customer ledgers,
payments and inventory through natural conversations.
TECHNOLOGY & DIFFERENTIATION
Beyond multilingual speech recognition, our architecture combines contextual
language understanding, customer and product matching, and AI agents that convert
commands into structured operations. A deterministic validation engine checks
identities, units, quantities, prices, totals and permissions before execution.
Ambiguous inputs trigger clarification rather than guesses, while corrections and
reversals maintain an auditable history.
Data protection is fundamental: encrypted storage, business-level data isolation,
role-based access, controlled data sharing and secure backups. During network
interruptions, encrypted local drafts and manual entries can be retained and
synchronized once connectivity returns. Cloud-based speech recognition will resume
when connectivity is available.
Unlike conventional accounting workflows, LedgerFlow prioritizes interruptible
transactions, gradual digitization and conversational access to business data.
BUSINESS MODEL & GROWTH
We plan an affordable, tiered subscription model with pricing based on business
requirements, users and voice usage. Actual pricing and operating costs will be
validated through pilot deployments. Efficient speech processing, usage limits and
optional premium features will help control recurring costs. We will begin with
assisted onboarding in local retail clusters, eventually expanding into inventory
intelligence, purchasing recommendations and accounting integrations.
TEAM & EXECUTION ADVANTAGE
We are Shubham Udsaria and Rahul Lahoti, working in the Research Data Science team
at Dunnhumby, with experience in large-scale retail data and retail media science.
Combined with our direct exposure to a family-run grocery business, we understand
both retail operations and the engineering required to solve their challenges.
OUR VISION
Make technology adapt to the way shopkeepers run their businesses, not the other
way around.
Build a working, mobile-first application called LedgerFlow – Voice-First Business
Management for Indian Retailers. This must be a functional prototype, not just a UI
mockup. Focus on reliable voice-driven transactions, simple usability and
maintainable production-oriented architecture.
1. Users and languages
Our users are small and medium-sized grocery wholesalers, retailers and their
employees, particularly in Tier 2 and Tier 3 Indian cities. Many have limited
technical knowledge and struggle with typing, spreadsheets and conventional
accounting software, although they are comfortable using basic smartphone
applications. They primarily speak Hindi, Hinglish and regional languages such as
Marwari, with different accents, pronunciations and mixed-language sentences.
Design primarily for Android smartphones, with large controls, minimal navigation
and an intuitive interface.
2. Voice interaction and main workflow
Use Wispr Flow integration as the compulsory primary voice-input solution, through
its supported integration or documented API capabilities. Do not invent or assume
undocumented SDK functionality. Keep the voice integration modular and clearly
identify any external integration dependency.
The main interface should use push-to-talk. When the user opens the app, they
select their business or firm and can immediately start speaking.
Example: "Shree Ganesh firm mein Ram Agarwal ko 50 kilo chana dal, 82 rupaye kilo,
udhaar par becha."
The application should understand the intent and extract the firm, customer,
product, quantity, unit, rate and payment status. Match customers and products
against records containing unique IDs, names and commonly used aliases. Calculate
the total and create a structured transaction draft. Display the customer, items,
quantities, rates and total on screen, then read the transaction back and request
confirmation before saving.
Allow spoken corrections such as "Pichle item ki quantity 20 se 25 kar do." Also
support queries such as "Ram Agarwal ka total baki kitna hai?" and retrieve answers
from actual saved business records, not generated or hardcoded responses.
3. Real-world shop operations
Support multiple independent transaction sessions. The user should be able to pause
an unfinished customer order, start another customer's transaction and return to
the previous order without losing its context. Clearly distinguish draft,
pending-confirmation and saved transactions.
Include customer ledgers, sales, purchases, receipts, payments, basic inventory,
multiple firms and owner/staff roles. Provide searchable transaction history,
reversal-based undo with audit logs, and CSV/PDF exports. Allow product
registration and identification using photographs, including loose and unlabeled
grocery products. Photographs must not be treated as reliable sources of actual
purchase or selling prices.
4. Noise, accents and incorrect input
Handle Hindi-English code-switching, regional accents, background shop noise and
imperfect pronunciation. Use explicit push-to-talk rather than continuous listening
and never automatically capture surrounding customer conversations.
When transcription confidence is low, repeat the understood input and request
clarification. Pay particular attention to quantities, prices, units, similar
product names and customer identities. Never silently guess ambiguous information.
Allow the user to correct entries through both voice and screen interactions.
5. Architecture, data and reliability
Use a modular architecture with clearly separated frontend, backend/API,
voice-recognition adapter, AI intent-processing layer, deterministic
transaction-validation engine and database.
The LLM should interpret natural language and generate structured JSON operations,
not directly modify financial records. Validate entity identities, quantities,
units, calculations, permissions and transaction states through deterministic
business logic before execution.
Persist customers, products, firms, transaction drafts, completed transactions and
audit history in a structured database. Use secure authentication, business-level
data isolation, role-based access, encrypted storage and backups.
During network interruptions, retain encrypted local drafts and allow manual
entries. Synchronize changes safely when connectivity returns, with duplicate
prevention and conflict handling. Do not claim cloud-based speech recognition or
LLM processing works offline.
Keep speech and LLM providers configurable through service adapters and environment
variables, without tightly coupling business logic to a particular model provider.
6. Interface and realistic demo data
Keep the home screen centered around one prominent microphone button, a firm
selector, recent transactions and simple shortcuts for Customer Ledger, Inventory
and Reports. Show a live transaction preview so shopkeepers can verify every item
before confirmation.
Include realistic seeded data with multiple firms, customers with similar names,
product variants, loose grocery items, suppliers and outstanding balances. Ensure
newly created transactions and corrections persist in the database.
7. Engineering quality and acceptance criteria
Use readable, modular and typed code, reusable UI components, clear API contracts,
schema validation, proper error handling and separation of business logic from
presentation. Include automated tests for calculations, ambiguous entity matching,
transaction corrections, duplicate submissions, permissions and offline
synchronization.
The working demo must execute a complete sale, pause and resume another customer's
order, correct a quantity, confirm the transaction and retrieve the updated
customer balance.
Prioritize correctness, reliability, privacy and real-world usability over
decorative UI or unnecessary AI features. Build the core MVP first, while keeping
clear extension points for advanced analytics, Tally integration, forecasting and
supplier services.
WHO BENEFITS
LedgerFlow targets traditional grocery wholesalers and medium-sized retailers,
their owners, employees and accounting staff, particularly in Tier 2 and Tier 3
cities.
India has approximately 2.42 crore unincorporated trade establishments, including
around 2.10 crore other retail trade establishments. Among trade establishments,
51.6% use the internet for business, while only 5.5% use computers. A 2025
retail-focused MSME survey reported that approximately 70% of respondents DO NOT
use accounting tools, indicating a massively underserved market with scope for
digital bookkeeping, while also serving existing software users through easier
voice-based entry and analytic tools integration.
WHAT CHANGES : FROM REPEATED PAPERWORK TO ONE BUSINESS RECORD
Small retailers manage sales, purchases, credit, payments and inventory across
multiple registers, repeatedly writing and calculating the same information.
LedgerFlow captures transactions once through natural voice commands and turns them
into validated, searchable records across customer accounts, inventory and business
reports.
For example, a shopkeeper says, "Ram Agarwal ko 50 kilo chana dal, 82 rupaye kilo,
udhaar par becha." LedgerFlow prepares the transaction, displays the customer,
items, quantities, rates and ₹4,100 total, and asks for confirmation. The owner can
pause Ram's order, handle another customer and resume it, correct entries through
voice and instantly check outstanding balances or stock.
In our family grocery business, three accounting staff handle separate tasks:
converting rough slips into proper records, calculating stock and purchase
summaries, and entering bills and sales into Tally for GST. LedgerFlow reduces
repeated paperwork and data entry, allowing accountants to focus more on
verification, reconciliation, auditing and financial management.
Over time, sales and purchase history can power stock recommendations, seasonal
forecasting, slow-moving product alerts and retail analytics. With separate
permission, shopkeepers could also access better supplier and brand offers or share
selected records with lenders for credit assessment.
HOW WE WILL MEASURE SUCCESS
The real impact would be reflected & measured not just through faster entries, but
also reduced accounting workload, faster transactions, improved record accuracy and
better business control. Our success shall be defined by :&#x20;
- Reduction in transaction recording and retrieval time.
- Reduction in repetitive accounting preparation and re-entry hours.
- Accuracy of audited, confirmed transaction records.
- Percentage of eligible sales, purchases and payments captured digitally.
We will compare existing workflows with application usage, tracking accountant
hours, reconciliation time, missed transactions, stock discrepancies,
overdue-payment visibility, active usage and willingness to pay.
MAIN RISK
Background noise, regional accents, mixed languages, similar product names and poor
connectivity can cause errors or slow adoption. We will use push-to-talk,
confirmation, clarification instead of guessing, auditable corrections, assisted
onboarding and encrypted local drafts. Owners can choose local-only storage without
cloud sharing. We also need robust offline support : during network outages, the
app should securely store drafts and sync later.
Sources & Assumptions: MoSPI ASUSE 2025; PayNearby MSME Digital Index 2025; Wispr
Flow India FAQ; AI4Bharat IndicConformer. Market figures cover unincorporated
establishments; accounting-tool adoption is from a separate survey sample and is
not a national penetration estimate.
Points:
Voice differentiation
Tech:
Git
docker
python
app
The brief
The main task in your product is done by speaking. Think of something people in
India do today by typing, tapping or filling forms, and make it work by voice.
Choose one theme, then a real problem within it. Extend your Round 1 idea or start
a new one.
Pick one theme
Public infrastructure and civic services
Healthcare access
Inclusive education
Livelihoods and small business
Everyday access for all
What you submit
See all rules →
1
Code on GitHub
Public, and starts without any secret keys.
2
YouTube demo
Public or unlisted, up to 3 minutes, showing your product working.
3
Pitch deck
A PDF covering the problem, your users, what it depends on and your launch plan.
4
Live link
Optional. A small bonus if it works.
Build requirements
Build a working prototype, not a full product. You will build the full version at
the finale. Send us three things. A live link is optional. You can submit only
once, by 30 Nov, 11:59 pm.
1 · Your code on GitHub
We start your app from this code. If it does not start, your build cannot move
ahead, so check each point:
Keep your GitHub project public, so we can open it.
Add a Docker setup file (docker-compose.yml). It lets us start your app with one
command.
Your app must start and show its main screen without any secret keys (like an
OpenAI or Google key). We do not add keys for you. If a feature needs one, it can
show a “key not set” message.
Write your own code during the hackathon, about 300 lines or more. A starter
template with only small changes will not pass.
2 · Demo video on YouTube
Public or unlisted, 3 minutes or less. Show your product working.
3 · Pitch deck (PDF)
We read the words in your deck, not the pictures, so write your key points as text.
Cover:
Problem and solution: who has the problem and how your product solves it
Who it is for: who your users are and how many of them there could be
What it depends on: the voice tools, AI models or other services you use, and what
happens if they get costly or stop working
Launch plan: how you will reach your first users and grow
4 · Live link (optional)
A link where anyone can try your product. You get a small bonus if it works. Not
having one never counts against you. You host it yourself.
Tip: before you submit, ask a friend to download your code from GitHub and start
it. If it works for them, it will work for us.
""" 