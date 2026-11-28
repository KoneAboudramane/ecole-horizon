import { TestBed } from '@angular/core/testing';
import { describe, it, expect } from 'vitest';
import { Store } from '../store';
import { TemplateId } from '../models';
import { bulletinHtml } from './bulletin-html';
import { groupTotal, normalizeBulletin, orderedRows } from '../bulletin-config';

const TPLS: TemplateId[] = ['classique', 'moderne', 'compact'];

function setup() {
  const s = TestBed.inject(Store);
  const st = s.studentById().get('s-marie')!;
  return { s, st };
}

describe('Bulletin à l’écran', () => {
  it('sans réglage, le bulletin habituel ne change pas', () => {
    const { s, st } = setup();
    s.updateSchool({ bulletin: {} });
    for (const tpl of TPLS) for (const pub of [true, false]) expect(bulletinHtml(s, st.id, tpl, pub)).toMatchSnapshot(`${tpl}-${pub}`);
  });

  it('suit la présentation choisie par l’école', () => {
    const { s, st } = setup();
    const codes = s.subjects().map((x) => x.id);
    s.updateSchool({ bulletin: {
      groupes: [{ nom: 'Lettres', matieres: ['fr', 'an'].filter((c) => codes.includes(c)) }, { nom: 'Sciences', matieres: ['ma'] }],
      colonnes: { cmoy: { on: false }, matiere: { titre: 'Disciplines' }, points: { titre: 'Moy × Coef' } },
      titre: 'BULLETIN DU {periode}', ligne_entete: 'Ministère de l’Éducation nationale', signatures: ['', 'Le directeur des études', ''],
      pied: 'Bulletin à conserver précieusement.', blocs: { assiduite: false },
    } });
    const h = bulletinHtml(s, st.id, 'classique', true);
    expect(h).toContain('Disciplines');
    expect(h).toContain('Moy × Coef');
    expect(h).not.toContain('Moy. classe');
    expect(h).toContain('<tr class="grp"><td colspan="8">Lettres</td></tr>');
    expect(h).toContain('Total Sciences');
    expect(h).toContain('Autres matières');
    expect(h).toContain(`BULLETIN DU ${s.term().label}`);
    expect(h).toContain('Ministère de l’Éducation nationale');
    expect(h).toContain('Le directeur des études');
    expect(h).toContain('Bulletin à conserver précieusement.');
    expect(h).not.toContain('Assiduité');
    for (const tpl of ['moderne', 'compact'] as TemplateId[]) {
      const x = bulletinHtml(s, st.id, tpl, true);
      expect(x).toContain('Total Lettres');
      expect(x).toContain('BULLETIN DU');
    }
    s.updateSchool({ bulletin: {} });
  });
});

describe('Images et cadre du bulletin', () => {
  it('bannière, filigrane, signature, tampon et cadre', () => {
    const { s, st } = setup();
    const png = 'data:image/png;base64,iVBORw0KGgo=';
    s.bulletinImages.set({ banniere: png + 'A', filigrane: png + 'B', signature: png + 'C', tampon: png + 'D' });
    s.updateSchool({ bulletin: { cadre: 'double' } });
    for (const tpl of TPLS) {
      const h = bulletinHtml(s, st.id, tpl, true);
      expect(h).toContain('class="ban" src="' + png + 'A"');
      expect(h).toContain('class="wm" src="' + png + 'B"');
      expect(h).toContain('<div class="sigimg"><img src="' + png + 'C" alt=""><img src="' + png + 'D" alt=""></div>');
      expect(h).toContain('has-wm cadre-double');
    }
    expect(bulletinHtml(s, st.id, 'classique', true)).not.toContain('République de Côte d’Ivoire'); // la bannière remplace l'en-tête
    s.bulletinImages.set(null);
    s.updateSchool({ bulletin: {} });
  });
});

describe('Présentation du bulletin', () => {
  it('range les matières par groupe et calcule le total de chaque groupe', () => {
    const rows = [{ c: 'an', moy: 12, coef: 2 }, { c: 'fr', moy: 10, coef: 3 }, { c: 'ma', moy: 16, coef: 4 }, { c: 'sv', moy: null, coef: 2 }];
    const cfg = normalizeBulletin({ groupes: [{ nom: 'Lettres', matieres: ['fr', 'an'] }, { nom: 'Sciences', matieres: ['ma'] }] });
    const out = orderedRows(rows, (r) => r.c, cfg);
    expect(out.map((r) => r.kind === 'matiere' ? r.row.c : `${r.kind}:${r.nom ?? 'autres'}`)).toEqual(
      ['groupe:Lettres', 'fr', 'an', 'total:Lettres', 'groupe:Sciences', 'ma', 'total:Sciences', 'groupe:autres', 'sv', 'total:autres']);
    const t = groupTotal([rows[1], rows[0]]);
    expect(t.coef).toBe(5);
    expect(t.points).toBe(54);
    expect(t.moy).toBeCloseTo(10.8);
    expect(groupTotal([rows[3]])).toEqual({ coef: 2, points: null, moy: null });
    expect(orderedRows(rows, (r) => r.c, normalizeBulletin({}))).toEqual(rows.map((row) => ({ kind: 'matiere', row })));
  });

  it('un réglage vide ou abîmé donne le bulletin habituel', () => {
    const b = normalizeBulletin(undefined);
    expect(b.groupes).toEqual([]);
    expect(Object.values(b.colonnes).every((c) => c.on && !c.titre)).toBe(true);
    expect(Object.values(b.blocs).every(Boolean)).toBe(true);
    expect(normalizeBulletin('xx')).toEqual(b);
    expect(normalizeBulletin({ colonnes: { matiere: { on: false } } }).colonnes.matiere.on).toBe(true);
  });
});
