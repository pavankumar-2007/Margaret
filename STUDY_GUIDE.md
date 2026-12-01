# Margret study guide

For the person running the sessions. One session takes about 25 minutes.

## Set-up (once)

- Same laptop, same room, same microphone for everyone.
- Quiet room. Close other tabs. Chrome or Edge only.
- Form link pasted into `static/config.js`. Old test data removed from `logs/sessions.jsonl`.
- Start the app with `start.bat`, open http://localhost:5000.

## Per participant

1. **Say** (about 2 min): "You will fix small Python programs with an AI assistant called Margret. First round you will use only voice or only typing, second round the other one. We are testing the tool, not you."
2. Press **Practice** and let them try the mic for a couple of minutes: speak, say "go to line 2", "run the code", "why did it fail?".
3. Check the AI provider bar at the top once: it should show the provider and model you want (green pill). Use the same provider and model for **every** participant. It locks itself while a study session is running, and the Results screen warns you if more than one was used.
4. Press **Session**, enter the next participant ID (P1, P2, P3, ...). Do not skip numbers, because odd and even decide which mode comes first.
5. Let them read each task and press **Start task** themselves. Tell them to press **I found the problem** the moment they know what is wrong (or what to write, in the feature task). Do not help. If the microphone fails, note it down and let them retry.
6. After Task 4 the final screen shows the questionnaire link. Ask them to fill it before they leave.
7. Write down anything unusual (noise, accent trouble, a bug in the app) in a notes file with the participant ID.

## What gets recorded automatically

Per task: mode, AI provider and model, solved or not, seconds to solve, whether and when they marked the problem as found, number of questions to the AI, number of runs, speech recognition errors, times the student had to correct the assistant, fixes applied, words per message, time to say or type each message, AI response time (provider call only) and round-trip time.

## Questionnaire (Google Form)

Answer scale for items 1 to 8: 1 = strongly disagree, 5 = strongly agree. Ask each item twice, once for **voice** and once for **text** (a grid question works well).

1. It was easy to ask the assistant what I wanted.
2. The assistant understood me the first time.
3. Getting help felt natural and did not interrupt my thinking.
4. I could move around the code easily.
5. I understood the error after the assistant explained it.
6. I felt in control of the changes made to my code.
7. I would use this way of working for my own assignments.
8. This mode was tiring or frustrating to use. (reverse scored)

Then:

9. Which mode did you prefer overall? (Voice / Text / No difference)
10. Why? (short answer)
11. When would voice help most, and when would text be better? (short answer)
12. Did anything go wrong with the microphone or the speech recognition? (short answer)
13. Have you used an AI assistant for programming before? (Never / Sometimes / Often)
14. Is English your first language? (Yes / No) Useful because accent affects recognition. Optional.

Put the participant ID as the first question so the form answers can be matched to the CSV.

## Analysis for the report

- With 8 to 12 participants, report means and the spread (min and max), and describe the trends. Formal significance tests will be weak at this size, so say so.
- Compare per participant: for each person, time to solve in voice vs text, then average the differences. This removes the difference between fast and slow people.
- Look at the order effect: compare the first round with the second round regardless of mode.
- Report the speech recognition error count and what kinds of errors happened (names, code words, noise).
- Combine the questionnaire preference with the measured times. People often prefer one mode and perform better in the other, which is worth discussing.

## Limits to write about

- Small sample, all students from one university.
- Tasks are short, so results may not carry over to long projects.
- Task set A is always round 1 and set B always round 2. Odd and even IDs swap which mode meets which set, which balances it, but the two sets are not perfectly equal in difficulty.
- Chrome's speech recognition may behave differently on other devices.
