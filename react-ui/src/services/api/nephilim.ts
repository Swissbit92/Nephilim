// ── NEPHILIM Progression System API ──────────────────────────────────────────

import { API_BASE_URL } from './base'

// ── Types ────────────────────────────────────────────────────────────────────

export interface RankProgress {
  current_rank: string;
  current_resonance: number;
  next_rank: string | null;
  resonance_needed: number;
  progress_percent: number;
}

export interface PersonaAffinity {
  user_id: string;
  persona_key: string;
  messages_count: number;
  affinity_level: number;
  first_conversation: string | null;
  last_conversation: string | null;
}

export interface LoreFragment {
  fragment_id: string;
  fragment_title: string;
  fragment: string;
  messages_required: number;
  rarity: string;
  unlocked: boolean;
  unlocked_at: string | null;
}

export interface SeekerSummary {
  exists: boolean;
  user_id: string;
  rank: string | null;
  total_resonance: number | null;
  faction_primary: string | null;
  faction_secondary: string | null;
  rank_progress: RankProgress | null;
  persona_affinities: PersonaAffinity[];
  unlocked_lore_count: number;
  created_at: string | null;
  updated_at: string | null;
}

// ── API Functions ────────────────────────────────────────────────────────────

// Get comprehensive seeker summary
export const getSeekerSummary = async (userId: string): Promise<SeekerSummary> => {
  const response = await fetch(`${API_BASE_URL}/nephilim/seeker/${userId}/summary`)
  if (!response.ok) {
    throw new Error(`Failed to fetch summary: ${response.statusText}`)
  }
  return response.json()
}

// Get rank progress
export const getRankProgress = async (userId: string): Promise<RankProgress> => {
  const response = await fetch(`${API_BASE_URL}/nephilim/seeker/${userId}/rank`)
  if (!response.ok) {
    throw new Error(`Failed to fetch rank progress: ${response.statusText}`)
  }
  return response.json()
}

// Get all lore fragments for a persona (with unlock status)
export const getPersonaLoreWithContent = async (userId: string, personaKey: string): Promise<LoreFragment[]> => {
  const response = await fetch(`${API_BASE_URL}/nephilim/seeker/${userId}/lore/${personaKey}/full`)
  if (!response.ok) {
    throw new Error(`Failed to fetch persona lore: ${response.statusText}`)
  }
  return response.json()
}

// Check and unlock new lore fragments
export const checkLoreUnlocks = async (
  userId: string,
  personaKey: string
): Promise<{ newly_unlocked: number; fragments: LoreFragment[] }> => {
  const response = await fetch(`${API_BASE_URL}/nephilim/seeker/${userId}/lore/${personaKey}/check`, {
    method: 'POST',
  })
  if (!response.ok) {
    throw new Error(`Failed to check lore unlocks: ${response.statusText}`)
  }
  return response.json()
}
