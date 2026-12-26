(function(){
  var q=new URLSearchParams(location.search),base=(window.ECOLE_API||'').replace(/\/+$/,'');
  if(!window.ECOLE_API&&q.get('api'))base=q.get('api').replace(/\/+$/,'');
  var f=document.getElementById('f'),inp=document.getElementById('c'),go=document.getElementById('go'),r=document.getElementById('r');
  function el(t,txt,cls){var e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e}
  function dfr(s){return new Date(String(s).slice(0,10)+'T12:00:00').toLocaleDateString('fr-FR',{day:'2-digit',month:'long',year:'numeric'})}
  function fcfa(n){return (+n||0).toLocaleString('fr-FR')+' FCFA'}
  function verdict(ok,title,sub){var v=el('div',null,'verdict'),i=el('div',ok?'✓':'!','ic'),t=el('div');i.setAttribute('aria-hidden','true');t.appendChild(el('b',title));if(sub)t.appendChild(el('span',sub));v.appendChild(i);v.appendChild(t);return v}
  inp.addEventListener('input',function(){var c=inp.value.toUpperCase().replace(/[^A-Z0-9]/g,'').slice(0,8);inp.value=c.length>4?c.slice(0,4)+'-'+c.slice(4):c});
  function check(code){r.hidden=false;r.className='card res';r.textContent='Vérification…';go.disabled=true;
    fetch(base+'/api/v1/public/recu/verifier/?c='+encodeURIComponent(code)).then(function(x){return x.json().catch(function(){return {}}).then(function(d){return {s:x.status,d:d}})}).then(function(o){
      r.textContent='';var d=o.d||{};
      if(o.s===200&&d.authentique){r.className='card res ok';r.appendChild(verdict(true,'Reçu authentique','Émis par '+(d.emetteur||'la plateforme')));
        var dl=el('dl');[['N° de reçu',d.numero],['Date',dfr(d.date)],['Reçu de',d.ecole],['Mode',d.mode]].forEach(function(x){dl.appendChild(el('dt',x[0]));dl.appendChild(el('dd',x[1]))});
        dl.appendChild(el('dt','Montant'));dl.appendChild(el('dd',fcfa(d.montant),'amt'));dl.appendChild(el('dd',d.montant_lettres,'lettres'));r.appendChild(dl);
        r.appendChild(el('p','Comparez avec le reçu que vous avez en main : si le numéro, la date ou le montant diffèrent, le document a été modifié.','warn'))}
      else if(o.s===429){r.className='card res ko';r.appendChild(verdict(false,'Trop d’essais','Patientez une minute, puis réessayez.'))}
      else{r.className='card res ko';r.appendChild(verdict(false,'Reçu introuvable',d.detail||'Aucun reçu ne correspond à ce code.'))}
    }).catch(function(){r.className='card res ko';r.textContent='';r.appendChild(verdict(false,'Vérification impossible','Le serveur ne répond pas. Vérifiez votre connexion et réessayez.'))}).then(function(){go.disabled=false})}
  f.addEventListener('submit',function(e){e.preventDefault();var c=inp.value.replace(/[^A-Z0-9]/gi,'');if(c.length!==8){r.hidden=false;r.className='card res ko';r.textContent='';r.appendChild(verdict(false,'Code incomplet','Le code compte 8 caractères, par exemple 7K3F-Q9XD.'));inp.focus();return}check(inp.value)});
  if(q.get('c')){inp.value=q.get('c');inp.dispatchEvent(new Event('input'));check(inp.value)}else inp.focus();
})();
