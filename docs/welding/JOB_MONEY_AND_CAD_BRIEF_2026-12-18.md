# Welding: job money, real simulations, simulation → quote (owner request 2026-12-18)

Owner, with screenshots of production (`/verticals/welding/jobs/1/`, `/verticals/welding/simulations/`):

1. **Job status buttons fail.** All five status buttons are shown; most give "That job status transition is
   not allowed." Show only the moves that make sense, allow finishing a small job in one step, and record
   the timestamps.
2. **Once a job is accepted the money must count, and costs must be taken into account.** Wire quote →
   job → payments → costs → profit. Honest accounting: an accepted job is money expected (owed); deposits
   and payments are money in when received; materials used and job costs reduce that job's profit; unknown
   cost is shown as unknown, never as zero.
3. **Simulations must work — "most welders use guesswork".** The bed/window/gate estimators must behave
   like real CAD: draw what the actual bed, window or gate looks like from the dimensions (members, bars,
   legs, rails), produce a real cut list and 6 m stock plan, and price it from the workshop's own material
   prices.
4. **Accepted simulation → active quote.** One tap turns a simulation into a draft quote (line items,
   labour, cut list) that the welder can edit and send.
