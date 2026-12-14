export type Badge = { key: string; icon: string; name: string; description: string; is_main: boolean; earned: boolean; earned_at: string | null }
export type Progress = {
  code: string; event_id: number; event_name: string; event_status: string; status: string
  school: string | null; school_class: string | null; activated_at: string | null
  signatures: number; goal: number; completed: boolean; paused: boolean
  alerts: { id: number; message: string; created_at: string }[]
  badges: Badge[]; badges_earned: number
  records: { project_id: number; project_code: string; title: string; scores: number[]; total: number; created_at: string }[]
  prizes: { id: number; prize: string; pickup: string; created_at: string; claimed_at: string | null }[]
}
export type Criterion = { id: number; label: string; weight: string }
export type Scheme = { id: number; version: number; scale_min: number; scale_max: number; criteria: Criterion[] }
export type Stand = { project_id: number; code: string; title: string; team_name: string; summary: string; location: string; course: string | null; scheme: Scheme; already_evaluated: boolean }
export type PublicProject = { id: number; code: string; title: string; team_name: string; summary: string; location: string; course: string | null; evaluated: boolean }
export type Notice = { id: number; audience: string; title: string; body: string; created_at: string; expires_at: string | null; read: boolean | null; school_id: number | null; class_id: number | null }
export type EventInfo = {
  id: number; slug: string; name: string; status: 'draft' | 'open' | 'closed' | 'archived'; timezone: string
  starts_at: string | null; ends_at: string | null; challenge_goal: number; completion_target_pct: number
  ranking_min_evaluations: number; ranking_min_score: string; ranking_min_evaluations_for_score: number
  ranking_policy: string; results_published: boolean; my_roles: string[]
}
export type Me = { kind: 'user' | 'visitor' | 'team'; user: { id: number; email: string; display_name: string; is_superadmin: boolean } | null; memberships: { event_id: number; role: string; project_id: number | null }[] }
export type Results = {
  project_id: number; code: string; title: string; team_name: string; evaluations: number; total_points: number; mean: number | null
  schemes: { scheme_id: number; version: number; evaluations: number; criteria: { criterion_id: number; label: string; mean: number | null; distribution: Record<string, number> }[] }[]
  records: { scores: number[]; total: number; created_at: string }[]; alerts: string[]
}
