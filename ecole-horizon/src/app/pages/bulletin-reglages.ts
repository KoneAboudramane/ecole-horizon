import { Component, computed, inject, signal, ChangeDetectionStrategy } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Store } from '../store';
import { BLOCS, Bloc, BulletinConfig, COLONNES, Colonne, normalizeBulletin } from '../bulletin-config';
import { TemplateId } from '../models';
import { BulletinRequest } from '../store';
import { dateFr } from '../format';
import { BulletinView } from './bulletins';

const OUVERTES: BulletinRequest['statut'][] = ['envoyee', 'en_cours', 'prete', 'a_corriger'];

const TEMPLATE_CHOICES: { id: TemplateId; n: string }[] = [{ id: 'classique', n: 'Classique' }, { id: 'moderne', n: 'Moderne' }, { id: 'compact', n: 'Compact' }];
// Images du bulletin : taille maximale en pixels avant envoi, et poids maximal accepté par le serveur (caractères de la data URL)
const IMAGE_KEYS = [
  { id: 'banniere', n: 'Bannière d’en-tête', d: 'Remplace l’en-tête habituel (logo, nom, pays). Image large, ex. 1600 × 300.', w: 1800, h: 450, max: 700_000 },
  { id: 'filigrane', n: 'Filigrane', d: 'Au centre de chaque page, très pâle (armoiries, logo).', w: 900, h: 900, max: 500_000 },
  { id: 'signature', n: 'Signature du directeur', d: 'Signature scannée, sous le titre du directeur.', w: 600, h: 240, max: 250_000 },
  { id: 'tampon', n: 'Tampon de l’école', d: 'À côté de la signature du directeur.', w: 500, h: 500, max: 350_000 },
];

/** Image prête à envoyer : réduite à w × h au plus, en PNG (transparence gardée) puis, si elle reste trop lourde, en JPEG. */
async function shrink(file: File, w: number, h: number, max: number): Promise<string> {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, w / bmp.width, h / bmp.height);
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(bmp.width * k)); c.height = Math.max(1, Math.round(bmp.height * k));
  c.getContext('2d')!.drawImage(bmp, 0, 0, c.width, c.height);
  let url = c.toDataURL('image/png');
  for (const q of [0.9, 0.8, 0.65, 0.5]) {
    if (url.length <= max) break;
    const j = document.createElement('canvas'); j.width = c.width; j.height = c.height;
    const g = j.getContext('2d')!; g.fillStyle = '#fff'; g.fillRect(0, 0, j.width, j.height); g.drawImage(c, 0, 0);
    url = j.toDataURL('image/jpeg', q);
  }
  return url;
}

const COL_LABEL: Record<Colonne, string> = {
  matiere: 'Matières', coef: 'Coef.', mc: 'Moy. cl.', compo: 'Compo.', moy: 'Moy./20', points: 'Points', rang: 'Rang', cmoy: 'Moy. classe', appr: 'Appréciation',
};
const COL_HELP: Record<Colonne, string> = {
  matiere: 'toujours affichée', coef: 'coefficient de la matière', mc: 'moyenne des notes de classe (devoirs, interrogations)', compo: 'note de composition',
  moy: 'moyenne de la matière sur 20', points: 'moyenne × coefficient', rang: 'rang de l’élève dans la matière', cmoy: 'moyenne de la classe dans la matière', appr: 'appréciation de l’enseignant',
};
const BLOC_LABEL: Record<Bloc, string> = {
  stats: 'Moyenne, plus forte et plus faible moyenne de la classe', assiduite: 'Assiduité (absences et retards)', conseil: 'Appréciation du conseil de classe', signatures: 'Cadre des signatures',
};
const SIGN_LABEL = ['Le professeur principal', 'Le directeur', 'Le parent ou tuteur'];
// Proposition de départ : on reconnaît les matières à leur nom
const LETTRES = /fran|angl|espag|allem|arab|lv|langue|philo|hist|g[ée]o|litt|lecture|expression|edhc|civi|moral|coran|qur/i;
const SCIENCES = /math|phys|chim|svt|scien|bio|info|techno|calcul/i;

/** Paramètres → Bulletins : présentation du bulletin de chaque cursus (groupes de matières, colonnes, blocs, titres),
 *  avec l'aperçu en direct d'un élève et un PDF d'essai. Un réglage vide donne le bulletin habituel. */
@Component({
  selector: 'app-bulletin-reglages',
  imports: [FormsModule, BulletinView],
  styles: `
    :host { grid-column: 1 / -1; display: block; min-width: 0; }
    .br { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); gap: 20px; align-items: start; }
    .br-prev { position: sticky; top: 12px; max-height: calc(100vh - 24px); overflow: auto; display: flex; flex-direction: column; gap: 8px; }
    .br-prev .row { gap: 8px; }
    .br-prev .field { flex: 1 1 160px; }
    @media (max-width: 1100px) { .br { grid-template-columns: 1fr; } .br-prev { position: static; max-height: none; } }
    .req { border: 1px dashed var(--line, #c9d1cc); border-radius: 10px; padding: 12px; background: color-mix(in srgb, var(--accent, #0b6b43) 4%, transparent); }
    .link { background: none; border: 0; padding: 0; color: var(--accent, #0b6b43); text-decoration: underline; cursor: pointer; font: inherit; }
    .imgs { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; }
    .img-item { border: 1px solid var(--line, #d6ddd9); border-radius: 10px; padding: 10px; display: flex; flex-direction: column; gap: 6px; }
    .img-item img { max-width: 100%; max-height: 70px; object-fit: contain; align-self: flex-start; background: repeating-conic-gradient(#eee 0 25%, #fff 0 50%) 0 0 / 12px 12px; }
    .img-empty { height: 40px; display: flex; align-items: center; }
    label.btn.disabled { opacity: .5; pointer-events: none; }
    .grp { border: 1px solid var(--line, #d6ddd9); border-radius: 10px; padding: 10px 12px; }
    .grp-head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .grp-head input { flex: 1 1 180px; }
    .subj { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .cols { display: grid; grid-template-columns: auto minmax(0, 1fr) minmax(120px, 200px); gap: 6px 12px; align-items: center; }
    .cols input[type=text] { width: 100%; }
    @media (max-width: 640px) { .cols { grid-template-columns: auto minmax(0, 1fr); } .cols .t { grid-column: 2; } }
  `,
  changeDetection: ChangeDetectionStrategy.Eager,
  template: `
  <div class="card pad stack"><h2>Présentation du bulletin</h2>
    <p class="small muted" style="margin:0">Adaptez le bulletin aux habitudes de l’école : groupes de matières, colonnes, titres et blocs. Le calcul des moyennes ne change pas.
      Sans réglage, le bulletin reste celui d’aujourd’hui. @if (s.cursusList().length > 1) { Ce réglage vaut pour le cursus en cours. }</p>
    <div class="tabs" role="tablist" aria-label="Façon de faire le bulletin">
      <button class="tab" type="button" role="tab" [class.on]="tab() === 'modele'" [attr.aria-selected]="tab() === 'modele'" (click)="way.set('modele')">1. Depuis notre modèle</button>
      <button class="tab" type="button" role="tab" [class.on]="tab() === 'perso'" [attr.aria-selected]="tab() === 'perso'" (click)="way.set('perso')">2. Personnaliser</button>
      <button class="tab" type="button" role="tab" [class.on]="tab() === 'mesure'" [attr.aria-selected]="tab() === 'mesure'" (click)="way.set('mesure')">3. Sur mesure</button>
    </div>
    @if (s.school().modeleSurMesure && tab() !== 'mesure') {
      <div class="banner info small">Votre école utilise un bulletin programmé sur mesure (onglet 3) : il remplace la mise en page. Les groupes, titres, images et cadre réglés ici s’y appliquent ; l’aperçu reste indicatif.</div>
    }
    <div class="br"><div class="stack" (input)="touch()" (change)="touch()">
    @if (tab() === 'modele') {
    @if (!s.apiMode()) {
      <p class="small muted">L’envoi de votre modèle à la plateforme se fait sur la version en ligne de l’application.</p>
    } @else if (!can()) {
      <p class="small muted">Seule la direction peut envoyer le modèle de bulletin de l’école.</p>
    } @else {
      <div class="req stack">
        <h3 style="margin:0">Bulletin préparé par la plateforme</h3>
        @if (openReq(); as r) {
          <div class="small"><b>{{ r.statut_label }}</b> · envoyée le {{ dateFr(r.cree.slice(0, 10)) }}{{ r.par ? ' par ' + r.par : '' }} ·
            <button class="link" type="button" (click)="s.openBulletinRequestFile(r)">voir le modèle envoyé</button></div>
          @switch (r.statut) {
            @case ('prete') {
              <div class="banner info stack small">
                <b>La plateforme a préparé votre bulletin.</b>
                @if (r.message) { <span>« {{ r.message }} »</span> }
                <label class="row"><input type="checkbox" [ngModel]="showProp()" (ngModelChange)="showProp.set($event)" /> Afficher la proposition dans l’aperçu</label>
                <div class="row"><button class="btn primary" type="button" [disabled]="reqBusy()" (click)="act(r, 'valider')">Valider : appliquer à nos bulletins</button></div>
                <label class="field"><span>Ou demandez une correction</span><textarea rows="2" maxlength="1000" [ngModel]="corr()" (ngModelChange)="corr.set($event)" placeholder="Ex. Le Français doit passer avant l’Anglais."></textarea></label>
                <div><button class="btn" type="button" [disabled]="reqBusy() || !corr().trim()" (click)="act(r, 'corriger')">Demander une correction</button></div>
              </div>
            }
            @case ('a_corriger') {
              <p class="small muted" style="margin:0">Correction demandée : « {{ r.correction }} ». La plateforme reprend la proposition ; vous serez prévenu.</p>
              <div><button class="btn sm" type="button" [disabled]="reqBusy()" (click)="act(r, 'annuler')">Annuler la demande</button></div>
            }
            @default {
              <p class="small muted" style="margin:0">La plateforme prépare un bulletin identique à votre modèle. Vous serez prévenu quand il sera prêt à valider ; rien ne change d’ici là.</p>
              <div><button class="btn sm" type="button" [disabled]="reqBusy()" (click)="act(r, 'annuler')">Annuler la demande</button></div>
            }
          }
        } @else {
          <p class="small muted" style="margin:0">Votre école utilise déjà un bulletin ? Envoyez-en une photo ou un PDF : la plateforme prépare la même présentation, que vous validez avant qu’elle s’applique. <b>Masquez le nom de l’élève.</b></p>
          <div class="row">
            <label class="btn sm">{{ reqFile() ? 'Changer de fichier' : 'Choisir la photo ou le PDF' }}<input type="file" accept="image/png,image/jpeg,image/webp,application/pdf" hidden (change)="pickReq($event)" /></label>
            @if (reqFile(); as f) { <span class="small">{{ f.name }}</span> }
          </div>
          <label class="field"><span>Remarque pour la plateforme (facultatif)</span><textarea rows="2" maxlength="1000" [ngModel]="reqNote()" (ngModelChange)="reqNote.set($event)" placeholder="Ex. Gardez notre en-tête et les matières groupées."></textarea></label>
          <div><button class="btn" type="button" [disabled]="!reqFile() || reqBusy()" (click)="sendReq()">Envoyer à la plateforme</button></div>
          @if (lastReq(); as l) { <span class="tiny muted">Dernière demande : {{ l.statut_label.toLowerCase() }} le {{ dateFr(l.maj.slice(0, 10)) }}.</span> }
        }
      </div>
    }
    }

    @if (tab() === 'perso') {
    <p class="small muted" style="margin:0">Réglez vous-même la présentation : l’aperçu à droite suit vos choix, puis enregistrez.</p>
    <h3 style="margin:6px 0 0">Groupes de matières</h3>
    @if (!f().groupes.length) {
      <p class="small muted" style="margin:0">Aucun groupe : les matières se suivent dans l’ordre habituel.</p>
      <div class="row"><button class="btn" type="button" [disabled]="!can()" (click)="propose()">Proposer Lettres, Sciences et Autres</button>
        <button class="btn" type="button" [disabled]="!can()" (click)="addGroup()">+ Créer un groupe</button></div>
    } @else {
      @for (g of f().groupes; track $index; let i = $index) {
        <div class="grp">
          <div class="grp-head">
            <input [disabled]="!can()" maxlength="40" [ngModel]="g.nom" (ngModelChange)="setName(i, $event)" [attr.aria-label]="'Nom du groupe ' + (i + 1)" placeholder="Nom du groupe (ex. Lettres)" />
            <button class="btn sm" type="button" [disabled]="!can() || i === 0" (click)="move(i, -1)" aria-label="Monter le groupe">↑</button>
            <button class="btn sm" type="button" [disabled]="!can() || i === f().groupes.length - 1" (click)="move(i, 1)" aria-label="Descendre le groupe">↓</button>
            <button class="btn sm danger" type="button" [disabled]="!can()" (click)="removeGroup(i)">Retirer</button>
          </div>
          <div class="subj">
            @for (m of s.subjects(); track m.id) {
              @if (owner(m.id) === -1 || owner(m.id) === i) {
                <button class="chip" type="button" [class.on]="owner(m.id) === i" [disabled]="!can()" (click)="toggle(i, m.id)">{{ m.name }}</button>
              }
            }
          </div>
          @if (!g.matieres.length) { <div class="tiny muted" style="margin-top:6px">Cliquez sur les matières de ce groupe. L’ordre des clics est l’ordre sur le bulletin.</div> }
        </div>
      }
      <div class="row"><button class="btn sm" type="button" [disabled]="!can() || f().groupes.length >= 10" (click)="addGroup()">+ Ajouter un groupe</button></div>
      @if (unassigned().length) {
        <div class="small muted">Sans groupe ({{ unassigned().join(', ') }}) : affichées à la fin, sous le nom ci-dessous.</div>
      }
      <div class="form-grid">
        <label class="field"><span>Nom du groupe des autres matières</span><input [disabled]="!can()" maxlength="40" [(ngModel)]="f().autres" placeholder="Autres matières" /></label>
      </div>
      <label class="row"><input type="checkbox" [disabled]="!can()" [(ngModel)]="f().sous_totaux" /> Afficher une ligne « Total » sous chaque groupe (coefficients, points et moyenne du groupe)</label>
    }

    <h3 style="margin:10px 0 0">Colonnes du tableau des notes</h3>
    <p class="small muted" style="margin:0">Décochez une colonne pour la retirer ; donnez-lui un autre titre si l’école en utilise un (laisser vide : titre habituel).</p>
    <div class="cols">
      @for (k of cols; track k) {
        <input type="checkbox" [disabled]="!can() || k === 'matiere'" [(ngModel)]="f().colonnes[k].on" [attr.aria-label]="'Afficher la colonne ' + colLabel[k]" />
        <span><b>{{ colLabel[k] }}</b> <span class="tiny muted">· {{ colHelp[k] }}</span></span>
        <input class="t" type="text" maxlength="20" [disabled]="!can() || !f().colonnes[k].on" [(ngModel)]="f().colonnes[k].titre" [placeholder]="colLabel[k]" [attr.aria-label]="'Titre de la colonne ' + colLabel[k]" />
      }
    </div>
    <label class="row"><input type="checkbox" [disabled]="!can()" [(ngModel)]="f().enseignant" /> Nom de l’enseignant sous chaque matière</label>
    <div class="tiny muted">Les modèles Moderne et Compact n’ont que les colonnes Matière, Coef., Moyenne, Rang et Appréciation ; le PDF suit tous les choix.</div>

    <h3 style="margin:10px 0 0">Titres et textes</h3>
    <div class="form-grid">
      <label class="field"><span>Titre du bulletin</span><input [disabled]="!can()" maxlength="70" [(ngModel)]="f().titre" placeholder="BULLETIN DE NOTES · {periode}" /></label>
      <label class="field"><span>Ligne au-dessus du pays (facultatif)</span><input [disabled]="!can()" maxlength="80" [(ngModel)]="f().ligne_entete" placeholder="Ex. Ministère de l’Éducation nationale" /></label>
    </div>
    <div class="tiny muted">Dans le titre, écrivez {{ '{' }}periode{{ '}' }} pour afficher la période (ex. « BULLETIN DU {{ '{' }}periode{{ '}' }} » → « BULLETIN DU 1er trimestre »). Vide : titre habituel.</div>
    <div class="form-grid">
      @for (i of [0, 1, 2]; track i) {
        <label class="field"><span>Signataire {{ i + 1 }}</span><input [disabled]="!can()" maxlength="40" [ngModel]="f().signatures[i]" (ngModelChange)="f().signatures[i] = $event" [placeholder]="signLabel[i]" /></label>
      }
    </div>
    <label class="field"><span>Texte en bas du bulletin (facultatif)</span><input [disabled]="!can()" maxlength="200" [(ngModel)]="f().pied" placeholder="Ex. Il ne sera pas délivré de duplicata." /></label>

    <h3 style="margin:10px 0 0">Images et cadre</h3>
    <p class="small muted" style="margin:0">Images facultatives, enregistrées dès leur ajout (PNG, JPEG ou WebP ; une image trop grande est réduite automatiquement). Une image au fond transparent (PNG) rend mieux pour la signature, le tampon et le filigrane.</p>
    <div class="imgs">
      @for (k of imageKeys; track k.id) {
        <div class="img-item">
          <b>{{ k.n }}</b>
          <span class="tiny muted">{{ k.d }}</span>
          @if (images()[k.id]) { <img [src]="images()[k.id]" [alt]="k.n" /> } @else { <div class="img-empty tiny muted">Aucune image</div> }
          @if (can()) {
            <div class="row">
              <label class="btn sm" [class.disabled]="busy()">{{ images()[k.id] ? 'Remplacer' : 'Choisir une image' }}<input type="file" accept="image/png,image/jpeg,image/webp" hidden [disabled]="busy()" (change)="pickImage(k.id, $event)" /></label>
              @if (images()[k.id]) { <button class="btn sm" type="button" [disabled]="busy()" (click)="setImage(k.id, '')">Retirer</button> }
            </div>
          }
        </div>
      }
    </div>
    <label class="field"><span>Cadre autour de la page</span>
      <select [disabled]="!can()" [(ngModel)]="f().cadre"><option value="aucun">Aucun cadre</option><option value="simple">Cadre simple</option><option value="double">Cadre double</option></select></label>

    <h3 style="margin:10px 0 0">Blocs affichés</h3>
    @for (b of blocs; track b) {
      <label class="row"><input type="checkbox" [disabled]="!can()" [(ngModel)]="f().blocs[b]" /> {{ blocLabel[b] }}</label>
    }

    @if (can()) {
      <div class="row">
        <button class="btn primary" type="button" (click)="save()">Enregistrer la présentation</button>
        <button class="btn" type="button" (click)="reset()">Revenir au bulletin habituel</button>
      </div>
    }
    }

    @if (tab() === 'mesure') {
      @if (s.school().modeleSurMesure) {
        <div class="banner info small">Votre école utilise un bulletin programmé sur mesure : <b>{{ s.school().modeleSurMesureNom || s.school().modeleSurMesure }}</b>.
          Le PDF officiel suit ce modèle ; les moyennes ne changent pas et le QR code de vérification reste.</div>
        <p class="small muted" style="margin:0">Pour le modifier ou revenir aux modèles habituels, contactez la plateforme.</p>
      } @else {
        <p class="small muted" style="margin:0">Votre bulletin a une mise en page très particulière, impossible à obtenir avec l’onglet « Personnaliser » ?
          La plateforme peut programmer un modèle spécialement pour votre école. Contactez-la, ou envoyez votre modèle (onglet 1) en précisant
          « bulletin sur mesure » dans la remarque. Une fois prêt, il est attribué à votre école et apparaît ici.</p>
        <p class="small muted" style="margin:0">Aujourd’hui, votre école utilise les modèles habituels (Classique, Moderne, Compact).</p>
      }
    }
    @if (err()) { <div class="banner bad" role="alert">{{ err() }}</div> }
    </div>
    <aside class="br-prev">
      <b>Aperçu en direct</b>
      <div class="row">
        <label class="field"><span>Classe</span><select [ngModel]="cid()" (ngModelChange)="cid.set($event); sid.set('')">@for (c of s.classes(); track c.id) { <option [value]="c.id">{{ c.name }}</option> }</select></label>
        <label class="field"><span>Élève</span><select [ngModel]="student()" (ngModelChange)="sid.set($event)">@for (e of pupils(); track e.id) { <option [value]="e.id">{{ e.nom }} {{ e.prenoms }}</option> }</select></label>
      </div>
      <div class="chips">@for (t of templates; track t.id) { <button class="chip" type="button" [class.on]="tpl() === t.id" (click)="tpl.set(t.id)">{{ t.n }}</button> }</div>
      @if (student()) {
        <app-bulletin [studentId]="student()" [tpl]="tpl()" [published]="false" [config]="preview()" />
        @if (s.apiMode()) {
          <div class="row"><button class="btn" type="button" (click)="trialPdf()">Télécharger un PDF d’essai</button>
            <span class="tiny muted">Le PDF officiel avec ces réglages, sans les enregistrer.</span></div>
        }
      } @else { <div class="small muted">Aucun élève dans cette classe.</div> }
      <span class="tiny muted">L’aperçu suit vos réglages avant même l’enregistrement ; toutes les notes y figurent (bulletin provisoire).</span>
    </aside>
    </div>
  </div>`,
})
export class BulletinReglages {
  readonly s = inject(Store);
  readonly cols = COLONNES; readonly blocs = BLOCS; readonly colLabel = COL_LABEL; readonly colHelp = COL_HELP; readonly blocLabel = BLOC_LABEL; readonly signLabel = SIGN_LABEL;
  readonly can = computed(() => this.s.can('settings'));
  // Trois chemins, chacun son onglet : depuis le modèle de l'école, personnaliser, sur mesure
  readonly way = signal<'' | 'modele' | 'perso' | 'mesure'>('');
  readonly tab = computed(() => this.way() || (this.s.school().modeleSurMesure ? 'mesure' : this.openReq() ? 'modele' : 'perso'));
  // Copie de travail : rien n'est envoyé avant « Enregistrer »
  readonly f = signal<BulletinConfig>(normalizeBulletin(structuredClone(this.s.school().bulletin ?? {})));
  readonly err = signal('');
  // Aperçu en direct : un champ saisi modifie la copie de travail sur place ; `rev` signale le changement
  private readonly rev = signal(0);
  touch(): void { this.rev.update((n) => n + 1); }
  readonly preview = computed(() => {
    this.rev();
    const r = this.openReq();
    return this.showProp() && r?.statut === 'prete' ? normalizeBulletin(r.proposition) : structuredClone(this.f());
  });

  // Demandes de bulletin personnalisé (mode serveur)
  readonly dateFr = dateFr;
  readonly reqs = signal<BulletinRequest[]>([]);
  // Demande ouverte du cursus en cours (école à un seul cursus : identifiant de cursus vide côté interface)
  readonly openReq = computed(() => {
    const c = this.s.cursusId();
    return this.reqs().find((r) => OUVERTES.includes(r.statut) && (r.cursus === null || !c || String(r.cursus) === c)) ?? null;
  });
  readonly lastReq = computed(() => this.reqs().find((r) => !OUVERTES.includes(r.statut)) ?? null);
  readonly showProp = signal(true);
  readonly reqFile = signal<File | null>(null);
  readonly reqNote = signal('');
  readonly corr = signal('');
  readonly reqBusy = signal(false);
  private loadReqs = (() => { if (this.s.apiMode()) void this.reloadReqs(); })();
  async reloadReqs(): Promise<void> { this.reqs.set(await this.s.bulletinRequests()); }
  pickReq(ev: Event): void {
    const input = ev.target as HTMLInputElement;
    const f = input.files?.[0] ?? null;
    input.value = '';
    if (f && f.size > 5 * 1024 * 1024) { this.err.set('Fichier trop lourd (5 Mo au maximum). Réduisez la photo ou le PDF.'); return; }
    this.err.set(''); this.reqFile.set(f);
  }
  async sendReq(): Promise<void> {
    const f = this.reqFile();
    if (!f) return;
    this.reqBusy.set(true);
    const r = await this.s.sendBulletinRequest(f, this.reqNote().trim());
    this.reqBusy.set(false);
    this.err.set(r.error ?? '');
    if (r.ok) { this.reqFile.set(null); this.reqNote.set(''); await this.reloadReqs(); this.s.toast('Modèle envoyé à la plateforme. Vous serez prévenu quand la proposition sera prête.'); }
  }
  async act(r: BulletinRequest, action: 'annuler' | 'valider' | 'corriger'): Promise<void> {
    this.reqBusy.set(true);
    const res = await this.s.bulletinRequestAction(r.id, action, this.corr().trim());
    this.reqBusy.set(false);
    this.err.set(res.error ?? '');
    if (!res.ok) return;
    if (action === 'valider') { this.f.set(normalizeBulletin(structuredClone(this.s.school().bulletin ?? {}))); this.touch(); }
    this.corr.set('');
    await this.reloadReqs();
    this.s.toast(action === 'valider' ? 'Bulletin validé : il s’applique désormais à vos bulletins.' : action === 'corriger' ? 'Correction envoyée à la plateforme.' : 'Demande annulée.');
  }
  readonly templates = TEMPLATE_CHOICES;
  readonly tpl = signal<TemplateId>(this.s.school().template);
  readonly cid = signal(this.s.classes().find((c) => (this.s.studentsByClass().get(c.id)?.length ?? 0) > 0)?.id ?? this.s.classes()[0]?.id ?? '');
  readonly sid = signal('');
  readonly pupils = computed(() => this.s.studentsByClass().get(this.cid()) ?? []);
  readonly student = computed(() => { const p = this.pupils(); return p.some((e) => e.id === this.sid()) ? this.sid() : p[0]?.id ?? ''; });
  // Images du bulletin : enregistrées tout de suite (elles ne font pas partie de la copie de travail)
  readonly imageKeys = IMAGE_KEYS;
  readonly images = computed(() => this.s.bulletinImages() ?? {});
  readonly busy = signal(false);
  private loadImgs = (() => { void this.s.loadBulletinImages(); })();
  async setImage(key: string, dataUrl: string): Promise<void> {
    this.busy.set(true);
    const r = await this.s.setBulletinImage(key, dataUrl);
    this.busy.set(false);
    this.err.set(r.error ?? '');
    if (r.ok) this.s.toast(dataUrl ? 'Image enregistrée.' : 'Image retirée.');
  }
  async pickImage(key: string, ev: Event): Promise<void> {
    const input = ev.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) return;
    const k = IMAGE_KEYS.find((x) => x.id === key)!;
    try {
      await this.setImage(key, await shrink(file, k.w, k.h, k.max));
    } catch { this.err.set('Cette image n’a pas pu être lue. Choisissez un fichier PNG, JPEG ou WebP.'); }
  }
  async trialPdf(): Promise<void> {
    const st = this.s.studentById().get(this.student());
    if (st) await this.s.bulletinTrialPdf(st.id, this.tpl(), this.preview(), `bulletin-essai-${st.nom.toLowerCase()}.pdf`);
  }
  readonly unassigned = computed(() => {
    const taken = new Set(this.f().groupes.flatMap((g) => g.matieres));
    return this.s.subjects().filter((m) => !taken.has(m.id)).map((m) => m.name);
  });

  private edit(fn: (c: BulletinConfig) => void): void { const c = structuredClone(this.f()); fn(c); this.f.set(c); }
  owner(code: string): number { return this.f().groupes.findIndex((g) => g.matieres.includes(code)); }
  toggle(i: number, code: string): void {
    this.edit((c) => { const m = c.groupes[i].matieres; const k = m.indexOf(code); if (k >= 0) m.splice(k, 1); else m.push(code); });
  }
  setName(i: number, v: string): void { this.edit((c) => { c.groupes[i].nom = v; }); }
  addGroup(): void { this.edit((c) => { c.groupes.push({ nom: '', matieres: [] }); }); }
  removeGroup(i: number): void { this.edit((c) => { c.groupes.splice(i, 1); }); }
  move(i: number, d: number): void { this.edit((c) => { const [g] = c.groupes.splice(i, 1); c.groupes.splice(i + d, 0, g); }); }
  /** Lettres et Sciences d'après le nom des matières ; les autres restent dans « Autres matières ». */
  propose(): void {
    const subj = this.s.subjects();
    const sci = subj.filter((m) => SCIENCES.test(m.name)).map((m) => m.id);
    const let_ = subj.filter((m) => !sci.includes(m.id) && LETTRES.test(m.name)).map((m) => m.id);
    this.edit((c) => { c.groupes = [{ nom: 'Lettres', matieres: let_ }, { nom: 'Sciences', matieres: sci }]; c.autres = c.autres || 'Autres matières'; });
  }

  async save(): Promise<void> {
    const c = this.f();
    if (c.groupes.some((g) => !g.nom.trim())) { this.err.set('Donnez un nom à chaque groupe de matières.'); return; }
    const r = await this.s.saveSettingsAsync({ bulletin: c });
    this.err.set(r.error ?? '');
    if (r.ok) { this.f.set(normalizeBulletin(structuredClone(this.s.school().bulletin ?? {}))); this.s.toast('Présentation du bulletin enregistrée.'); }
  }
  async reset(): Promise<void> {
    const r = await this.s.saveSettingsAsync({ bulletin: {} });
    this.err.set(r.error ?? '');
    if (r.ok) { this.f.set(normalizeBulletin({})); this.s.toast('Le bulletin habituel est rétabli.'); }
  }
}
