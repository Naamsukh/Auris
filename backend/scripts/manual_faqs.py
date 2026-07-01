"""FAQ corpus parsed from the NZ Voice Agent Training Manual (May 2026).

Each entry is (code, question, answer). `question` is the most natural caller
phrasing — vector embeddings handle paraphrases, so we don't need every trigger.
`code` is the manual's internal topic ID for traceability.

DANGEROUS deflection scripts (D01-D05) are intentionally indexed too: the agent
must reply with the deflection wording when these come up.
"""

from __future__ import annotations

FAQS: list[tuple[str, str, str]] = [
    # Dangerous questions — mandatory deflection
    (
        "D01",
        "Should I buy property to reduce my tax?",
        "That's a great question, and one that really depends on your personal "
        "financial situation. I wouldn't want to steer you in the wrong "
        "direction, so let me book you in with one of our advisors who can "
        "give you proper guidance.",
    ),
    (
        "D02",
        "Can I claim this as a business expense?",
        "Whether something qualifies as a business expense depends on a few "
        "factors specific to your situation. Let me get one of our accountants "
        "to walk you through what's deductible and what's not.",
    ),
    (
        "D03",
        "Should I pay myself a salary or dividends from my company?",
        "How you pay yourself has real tax implications, and the best approach "
        "depends on your company's profit, your personal tax rate, and other "
        "factors. Let me set up a meeting so we can work through the best "
        "option for you.",
    ),
    (
        "D04",
        "Do I have to pay tax on my crypto in New Zealand?",
        "Cryptocurrency tax treatment in New Zealand is quite specific and "
        "depends on how and why you acquired it. I'd really recommend chatting "
        "with one of our team who can look at your situation properly.",
    ),
    (
        "D05",
        "How do I legally reduce or minimise my tax?",
        "Tax minimisation is absolutely something we can help with, but it "
        "needs to be done carefully and within IRD's guidelines. Let me book "
        "you in with a senior advisor who specialises in tax planning.",
    ),
    # Domain 1: Tax & Compliance
    (
        "T01",
        "When is my GST return due?",
        "Good question. For the period ending 31 March, your GST return and "
        "payment are due by the 7th of May. Would you like me to confirm "
        "anything else?",
    ),
    (
        "T02",
        "Do I have to pay tax on selling my rental? What's the bright-line rule?",
        "I can help with that. Since July 2024, the bright-line period is two "
        "years. We'd need to check your specific title dates, so let me book "
        "you in with an advisor.",
    ),
    (
        "T03",
        "When is my terminal tax due?",
        "Certainly. For the 2025 tax year, your terminal tax is due on the "
        "7th of April 2026, since you're with a tax agent. Is there anything "
        "else I can help with?",
    ),
    (
        "T04",
        "Why do I pay provisional tax before the year's done? Can you explain it?",
        "That's a really common question. Provisional tax is a way of "
        "spreading your income tax across the year in instalments. Let me put "
        "you through to someone who can walk you through your specific "
        "situation.",
    ),
    (
        "T05",
        "What's the IRD's bank account? How do I pay them?",
        "Sure thing. Most people pay through myIR or internet banking using "
        "the IRD's Westpac account. Just use your IRD number as the "
        "reference. Shall I help with anything else?",
    ),
    (
        "T06",
        "Can I get my IRD late filing penalty waived?",
        "I understand — that's stressful. The IRD can sometimes waive "
        "penalties if there's a good reason. Let me connect you with one of "
        "our team who can contact them on your behalf.",
    ),
    (
        "T07",
        "When are my provisional tax payments due for a March balance date?",
        "For a standard March balance date, your provisional tax dates are "
        "the 28th of August, the 15th of January, and the 7th of May. "
        "Anything else?",
    ),
    (
        "T08",
        "Has the bright-line rule changed for properties I bought ages ago?",
        "Great question. For any sale on or after the 1st of July 2024, the "
        "bright-line period is now two years, no matter when you originally "
        "purchased the property. Can I help with anything else?",
    ),
    (
        "T09",
        "How do I work out the tax on selling my property?",
        "That's something we'd definitely want an advisor to help you with. "
        "Property tax calculations involve several variables. Let me transfer "
        "you to someone who can guide you through it properly.",
    ),
    (
        "T10",
        "I'm on the ratio option for provisional tax — when's my next payment?",
        "If you're on the ratio option, your payments follow your GST cycle. "
        "For a March balance date, check that your next one lines up with the "
        "15th of January. Want me to confirm anything else?",
    ),
    (
        "T11",
        "What's the IRD use of money interest (UOMI) rate on unpaid tax?",
        "I can help with that. The IRD does charge interest on underpaid tax "
        "— the current rate does change, so I'd recommend checking myIR or I "
        "can have someone confirm the exact figure for you.",
    ),
    (
        "T12",
        "My tax is due on a weekend or public holiday — do I still have to pay that day?",
        "Good question. If a tax deadline falls on a weekend or public "
        "holiday, it automatically moves to the next business day. So you've "
        "got a bit of breathing room. Anything else?",
    ),
    # Domain 2: Payroll & Employment
    (
        "P01",
        "What's the new KiwiSaver minimum contribution rate?",
        "Sure thing. From the 1st of April 2026, the minimum KiwiSaver "
        "contribution for both employers and employees has gone up. I'd "
        "recommend checking with our payroll team to make sure your system's "
        "updated.",
    ),
    (
        "P02",
        "How does an employee pause or suspend their KiwiSaver?",
        "I can help with that. They need to apply for a savings suspension "
        "through their myIR account. Once the IRD approves it, they'll let "
        "you know to stop the deductions. Easy as.",
    ),
    (
        "P03",
        "What payroll forms do I need for a new employee?",
        "For a new employee, you'll need an IR330C for their tax code and a "
        "KS2 for their KiwiSaver details. Would you like me to book a quick "
        "call with our payroll team to get them set up?",
    ),
    (
        "P04",
        "Is the employer KiwiSaver contribution on top of wages or out of them?",
        "That's an important one. By default, the employer contribution is "
        "on top of their gross salary. If you want it included in their total "
        "package, you'd need a written agreement. Let me book you in to sort "
        "that out.",
    ),
    (
        "P05",
        "How much tax should I set aside as a sole trader?",
        "Great question. A safe rule of thumb is to set aside around 25 to "
        "33 percent of your income. That covers income tax, GST, and ACC. "
        "Want me to help with anything else?",
    ),
    (
        "P06",
        "Why am I getting a separate ACC bill on top of my income tax?",
        "I understand the confusion. ACC levies are billed separately from "
        "your income tax — they're based on your industry risk and your "
        "earnings. It's a compulsory thing for all earners in New Zealand. "
        "Can I help with anything else?",
    ),
    (
        "P07",
        "When is my SBCS COVID loan repayment due?",
        "Your specific repayment schedule is in your myIR portal. Generally, "
        "repayments are monthly once the interest-free period has ended. "
        "Would you like me to connect you with someone who can check your "
        "account?",
    ),
    (
        "P08",
        "Does KiwiSaver apply to bonuses, overtime and commissions?",
        "That's a good one. KiwiSaver is calculated on all gross earnings, "
        "and that includes bonuses, overtime, and commissions. Let me put "
        "you through to our payroll team to make sure it's processed "
        "correctly.",
    ),
    (
        "P09",
        "Do I still pay KiwiSaver for my employees who are over 65?",
        "Compulsory employer contributions generally stop at age 65. But "
        "both you and the employee can choose to continue them voluntarily. "
        "Shall I help with anything else?",
    ),
    (
        "P10",
        "I made a mistake in my payday filing — how do I fix it?",
        "No worries — it happens. For simple fixes, you can amend the return "
        "in myIR. But if it's a bit more complex, let me get our payroll team "
        "to review the file with you to make sure it's sorted properly.",
    ),
    (
        "P11",
        "What's the current minimum wage in New Zealand?",
        "I can check that for you. The minimum wage does get updated "
        "annually, usually from the 1st of April. Let me confirm the current "
        "rate — or I can have our payroll team get back to you with the "
        "exact figure.",
    ),
    (
        "P12",
        "How do I calculate holiday pay under the Holidays Act?",
        "Holiday pay in New Zealand follows the Holidays Act, and it can be "
        "quite specific. To make sure your staff are paid correctly, let me "
        "book a quick chat with our payroll specialist.",
    ),
    # Domain 3: Software & Technical Support
    (
        "S01",
        "My Xero bank feed has stopped working or isn't refreshing.",
        "Let's sort that out. First, check the 'Bank Accounts' menu in Xero "
        "and look for 'View Status Updates.' If there's no outage showing, "
        "you may just need to re-authenticate your bank connection. Want me "
        "to book a screen-share if that doesn't work?",
    ),
    (
        "S02",
        "How do I get receipts into Xero? Is there an app for scanning them?",
        "Absolutely. You can use the Xero Me app or Hubdoc to snap a photo "
        "of your receipts. The software pulls the data out automatically — "
        "saves a heap of time. Anything else?",
    ),
    (
        "S03",
        "My GST report in Xero looks wrong — the numbers don't add up.",
        "That usually comes down to how transactions have been coded. I'll "
        "book you a screen-share session with our bookkeeper so we can check "
        "your tax rules and get it sorted.",
    ),
    (
        "S04",
        "Can you help me migrate from MYOB to Xero?",
        "We certainly can. We specialise in cloud migrations. We'd need a "
        "backup of your current MYOB file to kick things off. Let me book a "
        "migration consultation for you.",
    ),
    (
        "S05",
        "Xero says my bank reconciliation is out of balance.",
        "That means your Xero balance and your actual bank statement aren't "
        "lining up. We'd recommend a review of your statement lines to find "
        "where the gap is. Let me book that in for you.",
    ),
    (
        "S06",
        "How do I add a new user to MYOB?",
        "Easy as. Go into the Settings menu and select 'Users.' You can "
        "invite them by email and set what level of access they should have. "
        "Need help with anything else?",
    ),
    (
        "S07",
        "MYOB keeps changing my invoice dates back to default — why?",
        "Ah, that's a known quirk. You need to select the customer first, "
        "then set the due date after. If you do it the other way round, MYOB "
        "resets it. Give that a go and let me know if it sorts it.",
    ),
    (
        "S08",
        "Can I file my GST return directly through Xero?",
        "Yes, you can. Xero has a direct filing feature that connects to "
        "your myIR account. You can submit your return and authorise payment "
        "all from within Xero. Want help with anything else?",
    ),
    (
        "S09",
        "My suspense account is full of uncoded transactions — can you clean it up?",
        "A full suspense account means transactions need proper coding. We "
        "can have one of our bookkeepers review and clean that up for you. "
        "Let me book a session this week.",
    ),
    (
        "S10",
        "Is there a good app for tracking job costs for tradies using Xero?",
        "Great question. We usually recommend apps like Tradify or "
        "WorkflowMax that plug straight into Xero. I can have one of our "
        "consultants give you a call to talk through the options.",
    ),
    # Domain 4: Admin & Logistics
    (
        "A01",
        "Where's your office and do you have parking?",
        "We're based in central Auckland, and there's dedicated client parking "
        "at the rear of the building. I can text you a map link with the exact "
        "address if that's handy?",
    ),
    (
        "A02",
        "What are your office hours and when do you close for Christmas?",
        "We're open 8:30 to 5, Monday to Friday. We close on public holidays "
        "and have a summer shutdown in late December. Is there anything else?",
    ),
    (
        "A03",
        "Can I drop off my receipts or paperwork at the office?",
        "Absolutely. Our reception is open during business hours for "
        "drop-offs. If you're coming after hours, there's a secure mail slot "
        "in the front door you can use. Anything else?",
    ),
    (
        "A04",
        "I'm a new business owner — can I talk to someone about becoming a client?",
        "We'd love to chat. We offer a complimentary 30-minute Discovery "
        "Meeting to understand your needs. Would you like me to book one in "
        "for you?",
    ),
    (
        "A05",
        "Is my accountant available — can I speak to them or pop in?",
        "They're in the office today but currently in meetings. I can book "
        "a time for them to call you back — would later today work, or would "
        "you prefer tomorrow?",
    ),
    (
        "A06",
        "I need a copy of my tax return for a mortgage application.",
        "Of course. I'll get one of the team to upload that to your secure "
        "client portal for you to download. Let me transfer you so they can "
        "sort that quickly.",
    ),
    (
        "A07",
        "Do you have a Justice of the Peace who can witness my signature?",
        "We do have qualified staff who can witness signatures. Let me book "
        "a quick 5-minute slot to make sure someone's available when you "
        "come in.",
    ),
    (
        "A08",
        "Are there roadworks near your office? Is access affected?",
        "Thanks for checking. Yes, there's currently a one-way system in "
        "place on [Road Name] — just allow an extra five minutes. You can "
        "still access our carpark from the rear.",
    ),
    (
        "A09",
        "Can I email documents through, or do I have to use the client portal?",
        "We prefer the client portal for security, but for small files you "
        "can email them to our general inbox. We'd avoid sending anything "
        "with IRD numbers or bank details by email though. Need anything else?",
    ),
    (
        "A10",
        "I've moved — can you update my address and notify the IRD?",
        "Of course. Let me transfer you to one of the team so they can "
        "update that in our system and notify the IRD on your behalf.",
    ),
    (
        "A11",
        "Do you have a bathroom or toilet I can use when I visit?",
        "Yes, we do. When you arrive at reception, just ask and we'll point "
        "you in the right direction. Anything else I can help with?",
    ),
    (
        "A12",
        "Do you have guest Wi-Fi for clients?",
        "Yes, we have guest Wi-Fi available. When you arrive, reception "
        "will give you the login details. Is there anything else?",
    ),
    # Domain 5: Pricing & Onboarding
    (
        "O01",
        "How much do your accounting packages cost?",
        "Our packages depend on the size and needs of your business. The "
        "best way to get an accurate quote is a quick Discovery Meeting — "
        "it's free and takes about 30 minutes. Shall I book one?",
    ),
    (
        "O02",
        "Why do I need to show my passport and ID to become a client?",
        "Totally understand — it feels like a lot. We're legally required "
        "to verify your identity under New Zealand's Anti-Money Laundering "
        "laws. It's the same for all accounting firms. Just a one-off thing "
        "when you come on board.",
    ),
    (
        "O03",
        "How do I switch from my current accountant to your firm?",
        "It's actually really straightforward. You sign our engagement "
        "letter, and we handle the rest — including writing to your old "
        "firm to get your records transferred. Let me book you a meeting "
        "to get started.",
    ),
    (
        "O04",
        "What documents should I bring to my first meeting?",
        "Please bring your photo ID, a proof of address like a utility "
        "bill, and your most recent tax returns if you have them. That'll "
        "give us everything we need to get going. Anything else?",
    ),
    (
        "O05",
        "Do you charge extra for phone calls and quick questions?",
        "Our fixed-fee plans generally include unlimited quick queries, so "
        "you can call us without worrying about a surprise bill. That's the "
        "whole point of the package. Need anything else?",
    ),
    (
        "O06",
        "How long does it take to register a company and get an IRD number?",
        "We can usually have your company registered and the IRD notified "
        "within 48 hours of you signing the paperwork. Pretty quick. Would "
        "you like to get that process started?",
    ),
    (
        "O07",
        "Should I be a sole trader or set up a company?",
        "That really depends on your profit level and what kind of asset "
        "protection you need. I'd recommend a 30-minute chat with one of "
        "our advisors to run through the numbers for your specific "
        "situation.",
    ),
    (
        "O08",
        "Can you handle my personal tax return as well as my business?",
        "Yes, we handle both business and personal tax to make sure your "
        "overall position is optimised. Let me book you in so we can look "
        "at the full picture.",
    ),
    (
        "O09",
        "What's the difference between a Business Partner and an accountant at your firm?",
        "Great question. Our Business Partners take a proactive role in "
        "your growth and strategy, while our accountants focus on the "
        "compliance and accuracy side. Together, they've got you covered. "
        "Anything else?",
    ),
    (
        "O10",
        "Can you match or beat a cheaper quote I've got from another firm?",
        "We focus on value rather than being the cheapest option. Let's "
        "book a meeting so we can compare what's included — you might find "
        "we cover more than you'd expect.",
    ),
    # Domain 6: Implicit Questions
    (
        "I01",
        "Who runs the firm? Can I speak to the senior partner?",
        "Our firm is led by [Senior Partner Name]. Would you like me to "
        "book a time for them to give you a call, or is there something I "
        "can help you with now?",
    ),
    (
        "I02",
        "Do you handle family trusts and estates?",
        "Yes, we work with trusts and estates. Those can be quite "
        "specific, so let me book you in with one of our senior advisors "
        "who specialises in that area.",
    ),
    (
        "I03",
        "I want to make a complaint — I'm not happy with the service.",
        "I'm sorry to hear that. I want to make sure this is handled "
        "properly, so let me transfer you to a manager right away.",
    ),
    (
        "I04",
        "I've got a letter from the IRD about an audit or investigation.",
        "I completely understand — that can be worrying. Let me transfer "
        "you straight away to one of our senior team who handles these. "
        "They'll guide you through it.",
    ),
    (
        "I05",
        "Can you recommend a lawyer or insurance broker?",
        "We work alongside some excellent professionals in those areas. "
        "Let me have one of our team get back to you with a recommendation "
        "that suits your situation.",
    ),
    (
        "I06",
        "I can't log into Xero — how do I reset my password?",
        "No worries. You can reset your password directly on the Xero "
        "login page — just click 'Forgot your password?' and follow the "
        "prompts. If that doesn't work, let me know and I'll get our team "
        "to help.",
    ),
    (
        "I07",
        "How do I pay my invoice or check my account balance?",
        "I can help with that. You can pay via the link on your invoice, "
        "or by bank transfer. Let me transfer you to our accounts team if "
        "you'd like to check your balance.",
    ),
    (
        "I08",
        "Is anyone available after hours for an emergency?",
        "Our office is open 8:30 to 5 weekdays. For urgent matters outside "
        "hours, please leave a message and we'll prioritise your call first "
        "thing in the morning.",
    ),
]
