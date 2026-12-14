// "Copiar" button on every code block of an article. The stored HTML has no
// button: without this script nothing appears.
(function () {
  'use strict';

  var blocks = document.querySelectorAll('.prose pre');
  if (!blocks.length) return;

  var LABELS = { idle: 'Copiar', copied: 'Copiado', error: 'Não foi possível copiar' };
  var MESSAGES = { copied: 'Código copiado.', error: 'Não foi possível copiar o código.' };

  // One live region for the page, as share.js has for the share bar.
  var feedback = document.createElement('p');
  feedback.className = 'visually-hidden';
  feedback.setAttribute('aria-live', 'polite');
  document.body.appendChild(feedback);

  // navigator.clipboard.writeText can reject for reasons unrelated to this
  // code (document not focused, no Clipboard API, a denied permission), so
  // the old execCommand technique is the fallback.
  function legacyCopy(text) {
    var textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    var succeeded = false;
    try {
      succeeded = document.execCommand('copy');
    } catch (e) {
      succeeded = false;
    }
    document.body.removeChild(textarea);
    return succeeded;
  }

  function copy(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return legacyCopy(text);
        }
      );
    }
    return Promise.resolve(legacyCopy(text));
  }

  function addButton(pre) {
    // textContent of the code element drops Pygments' spans. A block that
    // markdown-it left plain may have no <code>; the <pre> then stands in.
    var code = pre.querySelector('code') || pre;

    // The wrapper holds the button still while the <pre> scrolls sideways.
    var wrapper = document.createElement('div');
    wrapper.className = 'code-block';
    pre.parentNode.insertBefore(wrapper, pre);
    wrapper.appendChild(pre);

    var button = document.createElement('button');
    button.type = 'button';
    button.className = 'code-copy-button';
    button.textContent = LABELS.idle;
    wrapper.appendChild(button);

    var resetTimer = null;
    button.addEventListener('click', function () {
      copy(code.textContent.replace(/\n$/, '')).then(function (succeeded) {
        var status = succeeded ? 'copied' : 'error';
        button.textContent = LABELS[status];
        button.dataset.status = status;
        feedback.textContent = MESSAGES[status];
        clearTimeout(resetTimer);
        resetTimer = setTimeout(function () {
          button.textContent = LABELS.idle;
          delete button.dataset.status;
          feedback.textContent = '';
        }, 2000);
      });
    });
  }

  Array.prototype.forEach.call(blocks, addButton);
})();
