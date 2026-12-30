/* Duel invite links: the "Invite a friend to a duel" window on the Duels tab.
 * Making the link and sending it are two taps on purpose: phones block a
 * WhatsApp window that opens after waiting for the server. */
(function () {
  'use strict';

  var A = window.RR_ACTIONS = window.RR_ACTIONS || {};
  var $ = function (id) { return document.getElementById(id); };
  var open = [];

  function toast(message, kind) {
    if (typeof window.showToast === 'function') window.showToast(message, kind);
  }

  function chosen(name) {
    var box = document.querySelector('input[name="' + name + '"]:checked');
    return box ? box.value : null;
  }

  function shortDate(iso) {
    return new Date(iso + 'T00:00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
  }

  function showError(message) {
    $('diError').textContent = message || '';
    $('diError').hidden = !message;
  }

  function showLink(invite) {
    $('diResult').hidden = !invite;
    $('diCreate').hidden = !!invite;
    if (!invite) return;
    $('diUrl').value = invite.url;
    $('diWhatsapp').href = invite.whatsapp_url;
    $('diHint').textContent = 'For one friend. Works until ' + shortDate(invite.expires_on) + '.';
  }

  function copy(url) {
    var done = function () { toast('Link copied', 'success'); };
    var byHand = function () {
      var box = $('diUrl');
      box.value = url;
      $('diResult').hidden = false;
      box.focus();
      box.select();
      toast('Press and hold the link to copy it', 'info');
    };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(url).then(done, byHand);
    else byHand();
  }

  function button(label, action, token) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'tk-link';
    b.textContent = label;
    b.dataset.action = action;
    b.dataset.args = JSON.stringify([token]);
    return b;
  }

  function renderOpen() {
    var list = $('diOpenList');
    list.textContent = '';
    open.forEach(function (invite) {
      var li = document.createElement('li');
      var text = document.createElement('div');
      var until = document.createElement('small');
      text.textContent = invite.summary;
      until.textContent = 'Link works until ' + shortDate(invite.expires_on);
      text.appendChild(until);
      li.appendChild(text);
      li.appendChild(button('Copy', 'copyOpenDuelInvite', invite.token));
      li.appendChild(button('Cancel', 'cancelDuelInvite', invite.token));
      list.appendChild(li);
    });
    $('diOpen').hidden = open.length === 0;
  }

  async function loadOpen() {
    try {
      var res = await fetch('/api/duel-invites');
      if (!res.ok) return;
      open = (await res.json()).invites || [];
      renderOpen();
    } catch (e) { /* offline: the list just stays as it was */ }
  }

  A.openDuelInvite = function () {
    var modal = $('duelInviteModal');
    if (!modal) return;
    showError('');
    showLink(null);
    bootstrap.Modal.getOrCreateInstance(modal).show();
    loadOpen();
  };

  // Changing the duel after making a link means a new link is needed
  A.duelInviteChanged = function () { showError(''); showLink(null); };

  A.createDuelInvite = async function () {
    var btn = $('diCreate');
    if (btn.disabled) return;
    btn.disabled = true;
    showError('');
    try {
      var result = await window.challengeApiPost('/api/duel-invites', {
        challenge_type: chosen('di_type'),
        days: Number(chosen('di_days')),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone
      });
      if (!result.res.ok) throw new Error(result.data.error || 'The link could not be created. Try again.');
      showLink(result.data.invite);
      loadOpen();
    } catch (e) {
      showError(e instanceof TypeError ? 'You seem to be offline. Try again when you have a connection.' : e.message);
    } finally {
      btn.disabled = false;
    }
  };

  A.copyDuelInvite = function () { copy($('diUrl').value); };

  A.copyOpenDuelInvite = function (token) {
    var invite = open.find(function (i) { return i.token === token; });
    if (invite) copy(invite.url);
  };

  A.cancelDuelInvite = async function (token) {
    var invite = open.find(function (i) { return i.token === token; });
    try {
      var result = await window.challengeApiPost('/api/duel-invites/' + encodeURIComponent(token) + '/cancel');
      if (!result.res.ok) throw new Error(result.data.error);
      if (invite && $('diUrl').value === invite.url) showLink(null);
      toast('Link cancelled', 'success');
    } catch (e) {
      toast(e instanceof TypeError || !e.message ? 'The link could not be cancelled. Try again.' : e.message, 'error');
    }
    loadOpen();
  };
})();
