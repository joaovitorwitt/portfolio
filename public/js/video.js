// The article's video, loaded on click. Until then the page shows a link with
// the video's thumbnail, so YouTube's player, script and cookies load only for
// a reader who asks for them. Without this script the link opens YouTube.
(function () {
  'use strict';

  var block = document.querySelector('.video-embed');
  if (!block) return;

  var link = block.querySelector('.video-link');
  var src = block.dataset.embed;
  if (!link || !src) return;

  link.addEventListener('click', function (event) {
    // Ctrl, Cmd, Shift or middle click keep opening the video in a new tab.
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();

    var iframe = document.createElement('iframe');
    iframe.src = src;
    iframe.title = 'Vídeo: ' + (block.dataset.title || 'artigo');
    iframe.allow =
      'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
    iframe.allowFullscreen = true;
    // YouTube's embed refuses to play without knowing the page's origin.
    iframe.referrerPolicy = 'strict-origin-when-cross-origin';

    block.replaceChild(iframe, link);
    block.classList.add('is-playing');
    iframe.focus();
  });
})();
