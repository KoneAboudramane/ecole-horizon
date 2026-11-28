/** Présentation du bulletin choisie par l'école, pour chaque cursus : groupes de matières (avec un total par groupe),
 *  colonnes masquées ou renommées, blocs retirés, titre, signataires, ligne d'en-tête et texte de bas de page.
 *  Un réglage vide donne le bulletin habituel. Même lecture côté serveur : apps/grades/bulletin_config.py. */

/** Colonnes du tableau des notes, dans l'ordre des intitulés du bulletin (`BulletinLang.h`). */
export const COLONNES = ['matiere', 'coef', 'mc', 'compo', 'moy', 'points', 'rang', 'cmoy', 'appr'] as const;
export type Colonne = (typeof COLONNES)[number];
export const BLOCS = ['stats', 'assiduite', 'conseil', 'signatures'] as const;
export type Bloc = (typeof BLOCS)[number];
export const CADRES = ['aucun', 'simple', 'double'] as const;
export type Cadre = (typeof CADRES)[number];

export interface GroupeMatieres { nom: string; matieres: string[]; } // codes des matières, dans l'ordre du bulletin
export interface BulletinConfig {
  groupes: GroupeMatieres[];
  sous_totaux: boolean; // une ligne « Total » sous chaque groupe
  autres: string; // nom du groupe des matières sans groupe (vide : « Autres matières »)
  colonnes: Record<Colonne, { on: boolean; titre: string }>; // titre vide : intitulé habituel
  enseignant: boolean; // nom de l'enseignant sous la matière
  titre: string; // vide : titre habituel ; « {periode} » est remplacé par la période
  ligne_entete: string; // ligne au-dessus du pays (ex. ministère)
  blocs: Record<Bloc, boolean>;
  signatures: [string, string, string]; // professeur principal, direction, parent (vide : titre habituel)
  pied: string; // texte libre en bas du bulletin
  cadre: Cadre; // cadre autour de la page
}

const txt = (v: unknown, n: number) => String(v ?? '').trim().slice(0, n);

export function normalizeBulletin(raw: unknown): BulletinConfig {
  const r = (raw && typeof raw === 'object' ? raw : {}) as Record<string, any>;
  const cols = r['colonnes'] && typeof r['colonnes'] === 'object' ? r['colonnes'] : {};
  const blocs = r['blocs'] && typeof r['blocs'] === 'object' ? r['blocs'] : {};
  const sig = Array.isArray(r['signatures']) ? r['signatures'] : [];
  const groupes = (Array.isArray(r['groupes']) ? r['groupes'] : [])
    .filter((g: any) => g && txt(g.nom, 40))
    .map((g: any) => ({ nom: txt(g.nom, 40), matieres: (Array.isArray(g.matieres) ? g.matieres : []).filter(Boolean).map(String) }))
    .slice(0, 10);
  return {
    groupes, sous_totaux: r['sous_totaux'] !== false, autres: txt(r['autres'], 40),
    colonnes: Object.fromEntries(COLONNES.map((k) => [k, { on: k === 'matiere' || cols[k]?.on !== false, titre: txt(cols[k]?.titre, 20) }])) as BulletinConfig['colonnes'],
    enseignant: r['enseignant'] !== false, titre: txt(r['titre'], 70), ligne_entete: txt(r['ligne_entete'], 80),
    blocs: Object.fromEntries(BLOCS.map((b) => [b, blocs[b] !== false])) as BulletinConfig['blocs'],
    signatures: [0, 1, 2].map((i) => txt(sig[i], 40)) as [string, string, string],
    pied: txt(r['pied'], 200),
    cadre: (CADRES as readonly string[]).includes(r['cadre']) ? r['cadre'] : 'aucun',
  };
}

export type BulletinRow<T> = { kind: 'groupe'; nom: string | null } | { kind: 'matiere'; row: T } | { kind: 'total'; nom: string | null; rows: T[] };

/** Lignes du tableau des notes dans l'ordre du bulletin ; les matières sans groupe vont dans « Autres matières » (nom null). */
export function orderedRows<T>(rows: T[], codeOf: (r: T) => string, cfg: BulletinConfig): BulletinRow<T>[] {
  if (!cfg.groupes.length) return rows.map((row) => ({ kind: 'matiere', row }));
  const byCode = new Map(rows.map((r) => [codeOf(r), r]));
  const out: BulletinRow<T>[] = [];
  const pris = new Set<string>();
  const push = (nom: string | null, list: T[]) => {
    if (!list.length) return;
    out.push({ kind: 'groupe', nom }, ...list.map((row) => ({ kind: 'matiere' as const, row })));
    if (cfg.sous_totaux) out.push({ kind: 'total', nom, rows: list });
  };
  for (const g of cfg.groupes) {
    g.matieres.forEach((c) => pris.add(c));
    push(g.nom, g.matieres.map((c) => byCode.get(c)).filter((r): r is T => r !== undefined));
  }
  push(null, rows.filter((r) => !pris.has(codeOf(r))));
  return out;
}

/** Total d'un groupe : somme des coefficients, points obtenus et moyenne du groupe (sur les matières notées). */
export function groupTotal<T extends { moy: number | null; coef: number }>(rows: T[]): { coef: number; points: number | null; moy: number | null } {
  const notees = rows.filter((r) => r.moy !== null);
  const tc = notees.reduce((a, r) => a + r.coef, 0);
  const pts = notees.reduce((a, r) => a + (r.moy as number) * r.coef, 0);
  return { coef: rows.reduce((a, r) => a + r.coef, 0), points: notees.length ? pts : null, moy: tc ? pts / tc : null };
}
