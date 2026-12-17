# Why each matching method fails

Written by `python -m research.method_examples`. The binding rule (normalized) on the clean data, which scores 100% against the answer key (research/scorecard.md). No key is read here.

## Clean data (data/out)

| Method | Right | Wrong | What it does |
| --- | ---: | ---: | --- |
| literal | 579 | 21 | reads a code only when it is printed exactly as a code (A012, PC-1012). |
| normalized | 600 | 0 | reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. |
| fuzzy_basic | 413 | 187 | scores each deal by word overlap with the text and keeps only the top one. |
| fuzzy | 600 | 0 | reads lookalike letters (O for 0, l for 1), zero padding, agreement numbers and serials, and checks the deal against the stores and month. |
| agentic | 600 | 0 | takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. |

### Where literal fails

- **a code written with another separator ('A-030', 'NVR004250855')** (21 lines)
  - D0005 `RE NVR004250855`: 'NVR004250855' is A038. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A038.
  - D0027 `Nov 2025: NV R007-25-7761, A026`: 'NV R007-25-7761' is A023. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered A026; right is A026, A023.

### Where fuzzy_basic fails

- **no code; the stores and month decide** (151 lines)
  - D0004 `Deducted on INV-R003-315972 for 11/2025`: No code, so the stores and month decide, but word overlap picks the deal whose text shares the most words: A008; right is A009.
  - D0008 `NutriVale TPR Nov'25`: No code, so the stores and month decide, but word overlap picks the deal whose text shares the most words: A023; right is A027.
- **a code written with another separator ('A-030', 'NVR004250855')** (26 lines)
  - D0005 `RE NVR004250855`: 'NVR004250855' is A038. This method scores each deal by word overlap with the text and keeps only the top one. It answered no agreement; right is A038.
  - D0019 `Promo fee A-016 for Nov'25`: 'A-016' is A016. This method scores each deal by word overlap with the text and keeps only the top one. It answered A014; right is A016.
- **a deal read that the text does not name** (10 lines)
  - D0052 `Promo NV-R005-26-4631`: A060 is not named. This method scores each deal by word overlap with the text and keeps only the top one. It answered A060; right is no agreement.
  - D0117 `S0380 eye level shelf charges Jan-26`: A147 is not named. This method scores each deal by word overlap with the text and keeps only the top one. It answered A147; right is no agreement.

### What agentic would ask the model: 0 lines, 0 calls, ~0 tokens in


## Clumsy data (data/clumsy)

| Method | Right | Wrong | What it does |
| --- | ---: | ---: | --- |
| literal | 570 | 30 | reads a code only when it is printed exactly as a code (A012, PC-1012). |
| normalized | 582 | 18 | reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. |
| fuzzy_basic | 361 | 239 | scores each deal by word overlap with the text and keeps only the top one. |
| fuzzy | 595 | 5 | reads lookalike letters (O for 0, l for 1), zero padding, agreement numbers and serials, and checks the deal against the stores and month. |
| agentic | 586 | 14 | takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. |
| agentic_approved | 592 | 8 | agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. |

Agentic's 14 wrong free answers: 14 are among the lines it sends to the model (with approval), 0 are kept without asking.

### Where literal fails

- **a code written with another separator ('A-030', 'NVR004250855')** (12 lines)
  - D0005 `RE NVR004250855`: 'NVR004250855' is A038. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A038.
  - D0125 `NV-R005-25-9765 + A-061 02/2026`: 'A-061' is A061. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered A015; right is A061, A015.
- **the agreement named by its number ('agrmt no. 14'), not its code** (5 lines)
  - D0027 `Nov 2025: NV-R007-25-776l, agreement no 26`: 'agreement no 26' is A026. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A026, A023.
  - D0253 `agrmt no. 143 April 2026 claim`: 'agrmt no. 143' is A143. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A143.
- **a code with every character spaced ('A 0 7 1')** (4 lines)
  - D0006 `NV R008 2 5 4 0 2 3 ref`: 'NV R008 2 5 4 0 2 3' is A048. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A048.
  - D0231 `Agreement A 0 7 1 - end cap April 2026`: 'A 0 7 1' is A071. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A071.
- **a scanned letter in place of a digit (O for 0, l for 1)** (4 lines)
  - D0085 `AO30 and agmt # 48 pls chk`: 'AO30' is A030. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A030, A048.
  - D0272 `Promo NV-R008-26-Z61Z`: 'NV-R008-26-Z61Z' is A083. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A083.
- **only the serial of the promo code ('...4463')** (3 lines)
  - D0054 `promo ending in 9682 wala deduction`: 'ending in 9682' is A040. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A040.
  - D0067 `promo serial 6425 12/2025`: 'serial 6425' is A010. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A010.
- **the promo code broken into scrambled pieces** (2 lines)
  - D0420 `6471 / NV R007 26 - 06/2026 ref`: No free reading puts the pieces back together. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A136.
  - D0560 `RE 3526 / NV R008 26 wala deduction`: No free reading puts the pieces back together. This method reads a code only when it is printed exactly as a code (A012, PC-1012). It answered no agreement; right is A109.

### Where normalized fails

- **the agreement named by its number ('agrmt no. 14'), not its code** (5 lines)
  - D0027 `Nov 2025: NV-R007-25-776l, agreement no 26`: 'agreement no 26' is A026. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A026, A023.
  - D0253 `agrmt no. 143 April 2026 claim`: 'agrmt no. 143' is A143. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A143.
- **a code with every character spaced ('A 0 7 1')** (4 lines)
  - D0006 `NV R008 2 5 4 0 2 3 ref`: 'NV R008 2 5 4 0 2 3' is A048. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A048.
  - D0231 `Agreement A 0 7 1 - end cap April 2026`: 'A 0 7 1' is A071. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A071.
- **a scanned letter in place of a digit (O for 0, l for 1)** (4 lines)
  - D0085 `AO30 and agmt # 48 pls chk`: 'AO30' is A030. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A030, A048.
  - D0272 `Promo NV-R008-26-Z61Z`: 'NV-R008-26-Z61Z' is A083. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A083.
- **only the serial of the promo code ('...4463')** (3 lines)
  - D0054 `promo ending in 9682 wala deduction`: 'ending in 9682' is A040. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A040.
  - D0067 `promo serial 6425 12/2025`: 'serial 6425' is A010. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A010.
- **the promo code broken into scrambled pieces** (2 lines)
  - D0420 `6471 / NV R007 26 - 06/2026 ref`: No free reading puts the pieces back together. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A136.
  - D0560 `RE 3526 / NV R008 26 wala deduction`: No free reading puts the pieces back together. This method reads a code in any spacing (A 012, PC1012) but needs its own letters and digits; the binding rule. It answered no agreement; right is A109.

### Where fuzzy_basic fails

- **no code; the stores and month decide** (151 lines)
  - D0004 `Deducted on INV-R003-315972 for 11/2025`: No code, so the stores and month decide, but word overlap picks the deal whose text shares the most words: A008; right is A009.
  - D0008 `NutriVale TPR Nov'25`: No code, so the stores and month decide, but word overlap picks the deal whose text shares the most words: A023; right is A027.
- **a code with every character spaced ('A 0 7 1')** (30 lines)
  - D0006 `NV R008 2 5 4 0 2 3 ref`: 'NV R008 2 5 4 0 2 3' is A048. This method scores each deal by word overlap with the text and keeps only the top one. It answered A029; right is A048.
  - D0081 `NV R003 2 5 4 1 5 3 Dec 2025 kindly adjust`: 'NV R003 2 5 4 1 5 3' is A009. This method scores each deal by word overlap with the text and keeps only the top one. It answered A008; right is A009.
- **a scanned letter in place of a digit (O for 0, l for 1)** (27 lines)
  - D0003 `Promo NV-R001-25-O966 wala deduction`: 'NV-R001-25-O966' is A002. This method scores each deal by word overlap with the text and keeps only the top one. It answered A001; right is A002.
  - D0020 `NV-R006-25-So17 wala deduction`: 'NV-R006-25-So17' is A041. This method scores each deal by word overlap with the text and keeps only the top one. It answered A020; right is A041.
- **a code written with another separator ('A-030', 'NVR004250855')** (11 lines)
  - D0005 `RE NVR004250855`: 'NVR004250855' is A038. This method scores each deal by word overlap with the text and keeps only the top one. It answered no agreement; right is A038.
  - D0056 `Agreement A-017 - end cap Dec-25`: 'A-017' is A017. This method scores each deal by word overlap with the text and keeps only the top one. It answered A014; right is A017.
- **a deal read that the text does not name** (10 lines)
  - D0052 `Promo NV-R005-26-463l`: A060 is not named. This method scores each deal by word overlap with the text and keeps only the top one. It answered A060; right is no agreement.
  - D0117 `S0380 eye level shelf charges Jan-26`: A147 is not named. This method scores each deal by word overlap with the text and keeps only the top one. It answered A147; right is no agreement.
- **the agreement named by its number ('agrmt no. 14'), not its code** (9 lines)
  - D0001 `contract no. 4 Nov'25 claim`: 'contract no. 4' is A004. This method scores each deal by word overlap with the text and keeps only the top one. It answered A001; right is A004.
  - D0027 `Nov 2025: NV-R007-25-776l, agreement no 26`: Two deals are named; word overlap keeps only A023, right is A026, A023.
- **the agreement named by a spelled number ('deal fourteen')** (1 lines)
  - D0128 `As per agmt deal eleven, Jan-26`: 'deal eleven' is A011. This method scores each deal by word overlap with the text and keeps only the top one. It answered A058; right is A011.

### Where fuzzy fails

- **a deal read that the text does not name** (3 lines)
  - D0052 `Promo NV-R005-26-463l`: Fuzzy read: 'NV-R005-26-463l' reads as A060 (code, 0.82). It answered A060; right is no agreement.
  - D0157 `Promo fee A 7 7 9 for February 2026`: Fuzzy read: 'A 7 7' reads as A077 (code, 0.81). It answered A077; right is no agreement.
- **the promo code broken into scrambled pieces** (2 lines)
  - D0420 `6471 / NV R007 26 - 06/2026 ref`: Fuzzy read: no deal named and none covers the stores. It answered no agreement; right is A136.
  - D0560 `RE 3526 / NV R008 26 wala deduction`: Fuzzy read: no deal named and none covers the stores. It answered no agreement; right is A109.

### Where agentic fails

- **the agreement named by its number ('agrmt no. 14'), not its code** (5 lines)
  - D0027 `Nov 2025: NV-R007-25-776l, agreement no 26`: 'agreement no 26' is A026. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A026, A023.
  - D0253 `agrmt no. 143 April 2026 claim`: 'agrmt no. 143' is A143. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A143.
- **a scanned letter in place of a digit (O for 0, l for 1)** (4 lines)
  - D0085 `AO30 and agmt # 48 pls chk`: 'AO30' is A030. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A030, A048.
  - D0272 `Promo NV-R008-26-Z61Z`: 'NV-R008-26-Z61Z' is A083. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A083.
- **only the serial of the promo code ('...4463')** (3 lines)
  - D0054 `promo ending in 9682 wala deduction`: 'ending in 9682' is A040. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A040.
  - D0067 `promo serial 6425 12/2025`: 'serial 6425' is A010. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A010.
- **the promo code broken into scrambled pieces** (2 lines)
  - D0420 `6471 / NV R007 26 - 06/2026 ref`: No free reading puts the pieces back together. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A136.
  - D0560 `RE 3526 / NV R008 26 wala deduction`: No free reading puts the pieces back together. This method takes the free answer (rules, or fuzzy when it is sure) and sends the unsure lines to the model, only with approval. It answered no agreement; right is A109.

### Where agentic_approved fails

- **a scanned letter in place of a digit (O for 0, l for 1)** (4 lines)
  - D0085 `AO30 and agmt # 48 pls chk`: 'AO30' is A030. This method agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. It answered no agreement; right is A030, A048.
  - D0272 `Promo NV-R008-26-Z61Z`: 'NV-R008-26-Z61Z' is A083. This method agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. It answered no agreement; right is A083.
- **the agreement named by its number ('agrmt no. 14'), not its code** (2 lines)
  - D0027 `Nov 2025: NV-R007-25-776l, agreement no 26`: 'agreement no 26' is A026. This method agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. It answered no agreement; right is A026, A023.
  - D0397 `As per agmt contract no. 95, 07/2026`: 'contract no. 95' is A095. This method agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. It answered no agreement; right is A095.
- **only the serial of the promo code ('...4463')** (1 lines)
  - D0067 `promo serial 6425 12/2025`: 'serial 6425' is A010. This method agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. It answered no agreement; right is A010.
- **the promo code broken into scrambled pieces** (1 lines)
  - D0560 `RE 3526 / NV R008 26 wala deduction`: No free reading puts the pieces back together. This method agentic after approval: the unsure lines (confidence under 0.3) answered by the model, the rest free. From the recorded run in research/agentic_approved_clumsy.json. It answered no agreement; right is A109.

### What agentic would ask the model: 42 lines, 8 calls, ~6426 tokens in

- 16: the text names a deal no free method reads surely (garbled code, number or serial)
- 26: the text names something (a code fragment or number) and no reading finds a deal

## Where the model failed (recorded runs)

- llm D0359 `endcap fee May-26`: answered no agreement, right is A070. The reference names no agreement code. A070 covers both cited stores, S0019 and S0022, and is active throughout May 2026.
