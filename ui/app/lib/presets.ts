/**
 * Biological state presets — unified 0–10 physiological working scale.
 * Values are tonic overrides sent via PATCH /api/state.
 */

export interface Preset {
  name: string
  description: string
  variant: string
  values: Record<string, number>
}

export const PRESETS: Preset[] = [
  {
    name: 'Baseline',
    description: 'Healthy resting state — near personal setpoints',
    variant: 'default',
    values: {
      dopamine: 4.0,
      serotonin: 4.0,
      norepinephrine: 2.0,
      epinephrine: 0.6,
      oxytocin: 0.8,
      endorphins: 1.5,
      crh: 1.5,
      cortisol: 2.2,
      adenosine: 2.0,
      melatonin: 0.3,
    },
  },
  {
    name: 'Euphoria',
    description: 'Peak mood, high drive, warm bonded glow',
    variant: 'success',
    values: {
      dopamine: 7.2,
      serotonin: 7.2,
      norepinephrine: 3.5,
      oxytocin: 4.5,
      endorphins: 6.0,
      crh: 0.8,
      cortisol: 1.5,
      adenosine: 1.6,
    },
  },
  {
    name: 'Flow',
    description: 'Deep focus, sharp, engaged',
    variant: 'info',
    values: {
      dopamine: 6.0,
      serotonin: 5.4,
      norepinephrine: 4.5,
      crh: 1.2,
      cortisol: 2.2,
      endorphins: 3.0,
      adenosine: 1.8,
    },
  },
  {
    name: 'Loved',
    description: 'Warm bonding surge, safe and open',
    variant: 'success',
    values: {
      oxytocin: 5.5,
      serotonin: 6.5,
      endorphins: 4.8,
      dopamine: 5.2,
      norepinephrine: 2.2,
      crh: 0.8,
      cortisol: 1.4,
    },
  },
  {
    name: 'Anxious',
    description: 'On edge, high CRH / cortisol / NE',
    variant: 'warning',
    values: {
      crh: 6.0,
      cortisol: 6.2,
      norepinephrine: 6.5,
      epinephrine: 3.8,
      serotonin: 2.3,
      dopamine: 3.0,
      oxytocin: 0.5,
      endorphins: 1.0,
    },
  },
  {
    name: 'Despair',
    description: 'Low drive, hollow, emotionally raw',
    variant: 'error',
    values: {
      dopamine: 1.2,
      serotonin: 1.3,
      norepinephrine: 1.0,
      oxytocin: 0.4,
      endorphins: 0.5,
      crh: 3.5,
      cortisol: 4.6,
      adenosine: 5.5,
    },
  },
  {
    name: 'Lonely',
    description: 'Low warmth, mild opioid ache and tension',
    variant: 'warning',
    values: {
      oxytocin: 0.3,
      endorphins: 0.7,
      serotonin: 2.8,
      crh: 2.8,
      cortisol: 3.8,
      dopamine: 2.8,
      norepinephrine: 2.2,
    },
  },
  {
    name: 'Tender',
    description: 'Soft oxytocin warmth, calm and open',
    variant: 'success',
    values: {
      oxytocin: 3.8,
      serotonin: 5.5,
      endorphins: 3.6,
      dopamine: 4.6,
      norepinephrine: 1.8,
      crh: 0.9,
      cortisol: 1.6,
    },
  },
  {
    name: 'Irritable',
    description: 'Short fuse — stress elevated, mood floor low',
    variant: 'warning',
    values: {
      crh: 4.2,
      cortisol: 5.0,
      norepinephrine: 5.2,
      serotonin: 2.0,
      dopamine: 3.2,
      endorphins: 0.9,
    },
  },
  {
    name: 'Sleepy',
    description: 'Crushing adenosine sleep pressure + night phase',
    variant: 'default',
    values: {
      adenosine: 8.4,
      melatonin: 4.8,
      norepinephrine: 1.0,
      cortisol: 1.0,
      dopamine: 2.8,
    },
  },
]
