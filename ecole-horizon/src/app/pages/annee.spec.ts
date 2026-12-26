import { TestBed } from '@angular/core/testing';
import { describe, it, expect, vi } from 'vitest';
import { PlacementState, RolloverPlan, Store } from '../store';
import { AnneePage } from './annee';

/** Ouvre la page de la direction ; l'année en cours vient d'un passage (`last`), `total` élèves attendent une classe. */
async function open(can_undo: boolean, total: number) {
  const s = TestBed.inject(Store);
  vi.spyOn(s, 'can').mockReturnValue(true);
  const last = { from_year: '2025-2026', to_year: '2026-2027', date: '2026-07-01T10:00:00', can_undo, reason: null };
  vi.spyOn(s, 'rolloverPlan').mockResolvedValue({ plan: { from_year: '2026-2027', to_year: '2027-2028', rows: [], actions: {}, last } as unknown as RolloverPlan });
  vi.spyOn(s, 'placementState').mockResolvedValue({ state: { total, paid: 0, waiting: total, confirmed: 0, levels: [] } as unknown as PlacementState });
  const f = TestBed.createComponent(AnneePage);
  await vi.waitFor(() => expect(f.componentInstance.plan()).not.toBeNull());
  await Promise.resolve();
  const c = f.componentInstance;
  return { c, texte: async (n: 1 | 2) => { c.step.set(n); f.detectChanges(); await f.whenStable(); return (f.nativeElement as HTMLElement).textContent ?? ''; } };
}

describe('Fin d’année et nouvelle année', () => {
  it('propose le passage suivant à une école qui a déjà fait un passage, une fois la rentrée terminée', async () => {
    const { c, texte } = await open(false, 0);
    expect(c.rentree()).toBeNull();
    expect(c.step()).toBe(1);
    const t = await texte(2);
    expect(t).not.toContain('est déjà fait');
    expect(t).toContain('Nouvelle année');
  });

  it('reste sur le passage déjà fait tant que des élèves attendent une classe', async () => {
    const { c, texte } = await open(false, 4);
    expect(c.step()).toBe(3);
    expect(await texte(2)).toContain('est déjà fait');
  });

  it('reste sur le passage déjà fait tant qu’on peut l’annuler', async () => {
    const { c } = await open(true, 0);
    expect(c.rentree()?.to_year).toBe('2026-2027');
    expect(c.step()).toBe(3);
  });
});
