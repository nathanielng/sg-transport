# Adding cut-offs to the school finder

The school finder comes without MOE's cut-off and Primary 1 balloting figures, and works without them. This is how to add the ones you want. They are kept in your browser (`localStorage`) and are not sent to the app's server.

MOE's [terms of use](https://www.moe.gov.sg/terms-of-use) allow fair dealing for private study and research, and ask for written permission for commercial reuse. Please don't commit figures to this repo: `school-figures*.json` is ignored by git.

## The quick way

Open **Cut-offs and Primary 1 demand** at the foot of the school finder. The page reads MOE's file and pages itself, with no AI.

| For | What to do |
|---|---|
| All JCs, Millennia Institute and polytechnic courses | Download MOE's [list of JAE courses](https://www.moe.gov.sg/media/files/post-secondary/2027-jae/240be16f-8870-4b37-821e-4ae50200285a.pdf) (PDF, 63 pages, with the 2026 ranges), then press **Choose the PDF** |
| Secondary schools you like | In [SchoolFinder](https://www.moe.gov.sg/schoolfinder/secondary%20school), enter your postal code and tap the heart on each school. Open [your MOE shortlist](https://www.moe.gov.sg/shortlist), open **PSLE score ranges** on each, then select the whole page, copy it and paste it in the box |
| Primary schools near you | On [the balloting page](https://www.moe.gov.sg/primary/p1-registration/past-vacancies-and-balloting-data), enter your postal code and open the schools you want. Then select the whole page, copy it and paste it in the box |

MOE has no single list of PSLE ranges or balloting figures, so those two are for the schools you pick. They need one tap a school to open it, and one copy for all of them.

Check a few figures against MOE's page. The page names what it could not read, and never guesses. In MOE's PDF, a * on a JC range means that the course still had vacancies, and the app leaves the * out. Letters after a PSLE score, such as (D), are Higher Chinese grades and are left out too.

The PDF is made for each year's exercise, so its link changes. Look for the new one on MOE's [JAE pages](https://www.moe.gov.sg/post-secondary/admissions/jae). To read the PDF, the page fetches Mozilla's PDF.js from unpkg.com. The PDF itself stays in your browser.

Importing again adds to what is there, and replaces a figure for the same school, year and group.

**Export** keeps a copy, and is how to move the figures to another phone or computer: copying a whole page is easier on a computer. Browsers can clear a page's storage: Safari does after a week without a visit, unless the page is on your home screen.

## Figures from anywhere else

If MOE changes its pages, or your figures are from another source, an AI assistant can turn them into the app's format:

1. **Copy the text** with the figures. You can put several schools into one chat.
2. **Give the AI the prompt below**, with what you copied under it. The page has a button that copies the prompt.
3. **Paste the answer** in the same box, or save it as a file and choose it.
4. **Check a few figures** against the source. An AI can misread a table.

If anything in the AI's answer is wrong, nothing is imported, and the page says which entries to fix.

## The prompt

````text
Turn the text at the end into JSON for my school finder. Answer with the JSON alone.

Rules:
- Use only figures that are in the text I paste. Never fill in or guess one from memory. Leave out anything missing or unclear.
- Copy school names in full, as written, such as "Example Secondary School". For a course, "school" is the polytechnic.
- "year" is the year that the text gives for the figure. If the text gives no year, ask me for it instead of guessing.
- Make one entry for each school, year and group. If a range is a single number, use it for both low and high.
- Keep numbers as they are. Do not convert between scoring types.

Fields of an entry:
- Secondary school: "scale" is "PSLE", "group" is "PG1", "PG2", "PG3" or "IP", and "low" and "high" are the PSLE score range. Add "affiliated": true for a range that is for affiliated students.
- Junior college or Millennia Institute: "scale" is "L1R5" or "L1R4", as the text says, "group" is the course, such as "Arts" or "Science", and "low" and "high" are the net aggregate range.
- Polytechnic course: "scale" is "ELR2B2-A", "ELR2B2-B", "ELR2B2-C" or "ELR2B2-D", as the text says, "group" is the course name, and "low" and "high" are the net aggregate range.
- Primary school: "scale" is "P1", "group" is the phase, such as "2B" or "2C", and "places" and "applicants" are its vacancies and applicants. Add "ballot": true or false only if the text says so.

Format (the schools and numbers here are made up):
{
  "format": "sg-school-figures",
  "version": 1,
  "figures": [
    {"school": "Example Secondary School", "scale": "PSLE", "year": 2001, "group": "PG3", "low": 11, "high": 22},
    {"school": "Example Junior College", "scale": "L1R5", "year": 2001, "group": "Science", "low": 11, "high": 22},
    {"school": "Example Polytechnic", "scale": "ELR2B2-C", "year": 2001, "group": "Diploma in Examples", "low": 11, "high": 22},
    {"school": "Example Primary School", "scale": "P1", "year": 2001, "group": "2C", "places": 11, "applicants": 22, "ballot": true}
  ]
}

The text:
````

## The format

| Field | What it is |
|---|---|
| `school` | The school's name, as MOE writes it. Capitals and punctuation don't matter |
| `scale` | How it is scored: `PSLE`, `L1R5`, `L1R4`, `ELR2B2-A` to `ELR2B2-D`, or `P1` for Primary 1 demand |
| `year` | The year that MOE gives for the figure |
| `group` | Posting group, JC course, polytechnic course or Primary 1 phase |
| `low`, `high` | The lowest and highest score admitted. `high` is the cut-off. Not for `P1` |
| `affiliated` | Optional: `true` for a range that is for affiliated students |
| `places`, `applicants` | For `P1` only |
| `ballot` | Optional, for `P1`: whether there was a ballot |

Figures are only compared with others of the same scale, year and group. That matters from 2028 entry, when JCs move from L1R5 to L1R4 and polytechnics change how they work out ELR2B2.
