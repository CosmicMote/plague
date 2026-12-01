/** Definitions shown from the ⓘ icons next to chart titles. */

import type { Term } from "../components/InfoTip.svelte";

export const GLOSSARY = {
  E: { term: "E — Exposed", def: "Infected but still incubating; not yet showing symptoms and (by default) not yet contagious." },
  Ia: { term: "Ia — Infectious, asymptomatic", def: "Contagious without symptoms. Spreads less than symptomatic cases (half as much by default) and is only caught by testing or contact tracing." },
  Is: { term: "Is — Infectious, symptomatic", def: "Contagious and showing symptoms. Can be isolated; some go on to need hospital care." },
  H: { term: "H — Hospitalized", def: "Currently in hospital. No longer mixing in the community; may recover or die." },
  active: { term: "Active infections", def: "Everyone currently infected: E + Ia + Is + H." },
  rEff: {
    term: "R_eff — Effective reproduction number",
    def: "Average number of people each infected person goes on to infect, given today's immunity, behaviour and interventions. Above 1 the epidemic grows; below 1 it shrinks. Approximate: computed for the nation as a whole, ignoring geography.",
  },
  immune: { term: "Immune fraction", def: "Share of the population that is recovered or vaccinated (R + V)." },
  mult: { term: "Mean contact multiplier", def: "Average contact level relative to normal (1 = normal, 0.6 = 40% fewer contacts), combining voluntary caution and mandates, both eroded by fatigue." },
  risk: { term: "Perceived risk", def: "How dangerous people think things are, driven by recent local, state and national hospitalizations and deaths. Higher risk makes people cut contacts voluntarily." },
} satisfies Record<string, Term>;
