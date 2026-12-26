import { toCsv } from './format';
import { Api } from './api';

describe('Sécurité de l’interface', () => {
  it('un texte du tableau exporté ne devient jamais une formule', () => {
    expect(toCsv(['a'], [['=HYPERLINK("x")'], ['@x'], ['-2+3|cmd'], ['+225 07 01 02 03 04'], [-5], ['Aka']]).split('\r\n').slice(1))
      .toEqual(['"\'=HYPERLINK(""x"")"', "'@x", "'-2+3|cmd", '+225 07 01 02 03 04', '-5', 'Aka']);
  });
  it('la session continue avec les jetons remis après un changement de mot de passe', () => {
    const api = new Api();
    api.adopt({ access: 'a2', refresh: 'r2' });
    expect(api.hasSession).toBe(true);
    api.adopt(undefined);
    expect(api.hasSession).toBe(true);
  });
});
