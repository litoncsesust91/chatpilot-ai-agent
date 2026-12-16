# Phase 6 target-user pilot guide

Use this guide to find out whether small-business owners can connect their own business accounts and handle customer replies faster from ChatPilot. A working integration is not proof that businesses want or can use it. Keep Phase 6 in progress until the pilot evidence is recorded and reviewed.

## Who to invite

Invite owners or staff who personally answer customer messages for a small business. Include businesses that use at least two of Messenger, Instagram, and WhatsApp, and ask what they use before inviting them; do not imply that all three are equally important. Use Meta test assets or accounts the business has explicitly agreed to use. Do not ask for personal passwords or copy real customer messages into the scorecard.

Run the session with the participant controlling their own account and device. Explain what is a test, what might contact a real customer, and how to stop before connecting or sending anything. Get explicit consent before any real message is sent. Prefer a separate test customer account and a non-production conversation.

## Before the session

- Confirm the participant is in the intended target group and record which channels they use, approximate daily message volume, and who handles replies.
- Prepare one test business account for each channel the participant wants to try, plus a separate test customer account. Confirm the Meta app and callback are configured for those accounts.
- Have the participant complete the usual workflow for the same tasks in their existing messaging apps. Record task time and completion without viewing or recording message contents.
- Reset ChatPilot to a known state. Keep notes ready for task time, completion, help requested, errors, and the participant's own words.
- Do not coach during a task unless the participant is stuck. Record the point where help was needed, then continue so the session remains useful.

## Tasks to observe

1. **Connect accounts:** Starting in Settings, connect the channel accounts the participant chose. If Meta presents multiple Pages, ask them to add the intended Page only. Record elapsed time, whether they finish without help, and any confusing permission or selection step.
2. **Find the right conversation:** Send one clearly identifiable test message from each connected customer account. If the participant commonly receives quick-action replies, send a test with buttons and choose one from the customer account. Ask the participant to find each item in the unified inbox. Verify the channel and business-account label match its source. If the participant relies on photos, files, or videos, test one consented attachment and record whether the current type/caption summary is enough; ChatPilot does not render the media yet.
3. **Reply from the correct account:** Ask the participant to reply to each test conversation from ChatPilot. Verify the reply reaches the separate test customer and is sent by the intended business account. Record wrong-account attempts, uncertainty, and elapsed time.
4. **Recover from a delivery problem:** In a controlled test, use a known invalid or unavailable setup condition, or a provider-rejected test message. Ask the participant what they think happened and what they would do next. Do not induce ambiguous real-world delivery or encourage repeated sends when delivery is unknown.
5. **Return to the inbox:** After a short break or another task, ask where they would go to handle the next customer message. Ask whether they would use ChatPilot or return to the channel apps, and why.

For each task, record start/end time, success (yes/no), assistance (none / hint / hands-on), wrong account or channel (yes/no), and one short observation. Never record credentials or message content.

## Compare with the current workflow

For a fair comparison, use the same number of test conversations in ChatPilot and in the participant's normal workflow. Let them use the order they prefer, and note the order because the second run may be faster from practice. Measure from the moment they begin looking for a named test conversation until they confirm the reply was sent. Compare per-task times and completion; do not count a reply as complete based only on a button click.

## Debrief questions

- Which channel or account do you check most often, and which is easiest to miss?
- What did you expect to happen when you connected an account or sent a reply?
- Was it always clear which business account would send the reply? When was it unclear?
- What slowed you down or made you hesitate?
- What would make you return to ChatPilot tomorrow? What would make you go back to the separate apps?
- If you could change one thing before using this with customers, what would it be?

Ask open questions first. Do not lead with “Was this easier?” or treat polite interest as proof of demand. Ask what the participant would actually do on their next workday.

## Session scorecard

Copy one row per participant. Avoid personal or customer-identifying information.

| Participant code | Channels used today | Typical volume band | Current workflow | Connect time / help | Find-and-reply time in current apps | Find-and-reply time in ChatPilot | Correct source account every time? | Delivery understood/recovered? | Would use next workday? | Main friction / quote |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P___ |  | low / medium / high |  |  |  |  |  |  | yes / no / unsure |  |

Use participant-chosen volume bands rather than collecting exact message contents or customer details. Keep raw notes access-limited and delete them according to the team's normal research retention practice.

## Review and decision

After each session, summarize patterns across participants: which channels they actually use, connection failures, task completion, median task time in each workflow, assistance required, wrong-account risk, delivery confusion, and whether they intend to return. Separate observed behavior from opinions.

For the first directional round, aim for five independent target businesses and record the decision rule before testing. A suggested proceed gate is: at least four of five connect the chosen account and complete find-and-reply without hands-on help; no reply is sent through the wrong business account; median find-and-confirm-delivery time is at least 20% lower in ChatPilot than in the current workflow; and at least four of five say they would use ChatPilot on their next workday. Treat any wrong-account send as a stop-and-fix issue, regardless of the averages. If the participant sample or channel mix is smaller than planned, report that and do not silently lower the gate after seeing results.

This small first round is a usability signal, not statistical proof of broad demand. Report the number and type of participants, their actual channel mix, all failures, and the measured comparison. Count a reply as complete only when the test customer confirms receipt and the participant can explain what to do after a controlled delivery failure. If the gate is missed or people do not choose to return, fix the observed friction and repeat the pilot before expanding or calling Phase 6 complete.

## Evidence to attach to the Phase 6 review

- Session date, participant code and target-user fit (no unnecessary personal data).
- Channels selected by each participant and whether account connection succeeded.
- Per-task times, completion, help, account-routing and delivery observations.
- De-identified participant feedback and next-day/next-week return behavior if observed.
- Issues fixed after the pilot and results from any follow-up session.

See [the omnichannel inbox plan](omnichannel-inbox-plan.md) for product goals and [Meta channel setup](meta-channel-setup.md) for the test-account procedure.
