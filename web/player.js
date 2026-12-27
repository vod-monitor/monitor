const player = $('player');
const video = player.querySelector('video');
const speed = $('speed');
const quality = $('quality');
const playStatus = $('play-status');
let hls;

function stopPlayer() {
  hls?.destroy();
  hls = null;
  video.pause();
  video.removeAttribute('src');
  video.load();
}

function playbackError(message) {
  playStatus.textContent = message;
  $('retry').hidden = false;
}

async function playStream() {
  stopPlayer();
  const url = $('player-url').value;
  $('retry').hidden = true;
  playStatus.textContent = '加载中…';
  quality.replaceChildren(new Option('自动', '-1'));
  quality.disabled = true;
  video.defaultPlaybackRate = video.playbackRate = Number(speed.value);

  let Hls;
  try {
    ({default: Hls} = await import('./hls.min.mjs'));
  } catch {
    // Native HLS can still play if the module failed to load.
  }
  if (!player.open || url !== $('player-url').value) return;
  if (Hls?.isSupported()) {
    hls = new Hls({lowLatencyMode: false, backBufferLength: 30});
    hls.on(Hls.Events.MANIFEST_PARSED, (_, data) => {
      data.levels.forEach((level, index) => {
        quality.add(new Option(level.height ? level.height + 'p' : '线路 ' + (index + 1), index));
      });
      quality.disabled = data.levels.length < 2;
    });
    hls.on(Hls.Events.ERROR, (_, data) => {
      if (data.fatal) playbackError('播放失败，请检查源站或跨域限制');
    });
    hls.loadSource(url);
    hls.attachMedia(video);
  } else if (video.canPlayType('application/vnd.apple.mpegurl')) {
    video.src = url;
  } else {
    playbackError(Hls ? '当前浏览器不支持 HLS 播放' : '播放器加载失败');
    return;
  }
  video.play().catch(error => {
    if (error.name === 'NotAllowedError') playStatus.textContent = '请点击视频内的播放按钮';
  });
}

for (const button of document.querySelectorAll('.play')) {
  button.hidden = false;
  button.onclick = () => {
    const row = button.closest('.video-row');
    $('player-title').textContent = row.querySelector('.video-title').textContent;
    $('player-url').value = row.querySelector('input').value;
    player.showModal();
    playStream();
  };
}
video.onplaying = video.onresize = () => {
  if (video.videoHeight) playStatus.textContent = video.videoWidth + ' × ' + video.videoHeight;
};
video.onerror = () => playbackError('无法加载视频，请检查播放地址');
speed.onchange = () => { video.playbackRate = Number(speed.value); };
quality.onchange = () => { hls.currentLevel = Number(quality.value); };
$('retry').onclick = playStream;
$('close-player').onclick = () => player.close();
player.onclose = stopPlayer;
