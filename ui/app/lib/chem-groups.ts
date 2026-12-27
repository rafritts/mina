/**
 * The only chemistry slider list (RES-125) — Core 10 active neurosim variables.
 *
 * Every chemical listed here is actively driven, biologically distinct, and
 * compiled into Mina's interoceptive brief. Do not mount a second slider list.
 */
export const CHEM_EDITOR_GROUPS: { label: string; chemicals: readonly string[] }[] = [
  { label: 'Monoamines', chemicals: ['dopamine', 'serotonin', 'norepinephrine'] },
  { label: 'Bonding & comfort', chemicals: ['oxytocin', 'endorphins'] },
  { label: 'Stress', chemicals: ['cortisol', 'crh', 'epinephrine'] },
  { label: 'Sleep & clock', chemicals: ['adenosine', 'melatonin'] },
]

/** Flat union of Core 10 chemicals. */
export const CHEM_EDITOR_FIELDS: readonly string[] = CHEM_EDITOR_GROUPS.flatMap(
  (group) => group.chemicals,
)

const REQUIRED_CHEMICALS = [
  'dopamine',
  'serotonin',
  'norepinephrine',
  'oxytocin',
  'endorphins',
  'cortisol',
  'crh',
  'epinephrine',
  'adenosine',
  'melatonin',
] as const

const editorFields = new Set<string>(CHEM_EDITOR_FIELDS)
for (const name of REQUIRED_CHEMICALS) {
  if (!editorFields.has(name)) {
    throw new Error(`CHEM_EDITOR_GROUPS is missing ${name}`)
  }
}
