// Calibrate two dialogue rows entirely in the browser. No image leaves this page.
(() => {
  const root = document.querySelector("#calibration");
  const steps = [
    ["第一行选项", "框住完整的第一行，确保中心可点击。"],
    ["第二行选项", "点击第二行左上角，自动沿用第一行的宽高。"],
    ["选项图标", "已放大第一行。框住两行都有的固定图标，避开文字。"],
    ["文字区域", "在放大的第一行框住文字可能出现的范围，避开图标。"],
    ["操控图标", "框住对话时消失的固定图标，避开头像和冷却数字。"],
  ];
  root.innerHTML = `
    <style>
      #calibration:not([hidden]){display:grid;grid-template-columns:minmax(0,1fr) 254px;grid-template-rows:minmax(0,1fr);gap:16px;min-height:0;height:100%;width:100%;color:#1e2944}
      #calibration *{box-sizing:border-box}
      #calibration [hidden]{display:none!important}
      #calibration .cal-panel{background:white;border:1px solid #dfe4f0;border-radius:12px;min-width:0;padding:18px}
      #calibration h2{font-size:16px;line-height:1.4;margin:0}
      #calibration .cal-preview{display:grid;grid-template-rows:auto auto minmax(0,1fr) auto;gap:14px}
      #calibration .cal-line{display:flex;align-items:center;justify-content:space-between;gap:10px}
      #calibration .cal-note{color:#53617c;font-size:13px;line-height:1.5;margin:0}
      #calibration .cal-files{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
      #calibration .cal-files label{position:relative;border:1px solid #ccd3e5;border-radius:9px;cursor:pointer;padding:10px 12px;color:#4050b5;font-size:14px;font-weight:600}
      #calibration .cal-files span{display:block;font-weight:400;margin-top:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      #calibration input[type=file]{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}
      #calibration .cal-files label:focus-within,#calibration :focus-visible{outline:3px solid #4e5dc5;outline-offset:2px}
      #calibration .cal-surface{position:relative;display:grid;place-items:center;min-height:0;overflow:hidden;border-radius:9px;background:radial-gradient(#d9deec 1px,transparent 1px) 0 0/16px 16px,#f4f6fb}
      #calibration canvas{position:absolute;touch-action:none;-webkit-user-select:none;user-select:none;cursor:crosshair}
      #calibration .cal-empty{text-align:center;max-width:350px;padding:16px}
      #calibration .cal-empty svg{display:block;margin:auto auto 12px;color:#6271cc}
      #calibration .cal-empty strong{display:block;font-size:16px;margin-bottom:6px}
      #calibration .cal-controls{overflow:auto;display:flex;flex-direction:column;gap:14px}
      #calibration button,#calibration input[type=number]{font:inherit;font-size:14px;min-height:36px;border-radius:7px;border:1px solid #ccd3e5;background:#fff;color:inherit;padding:6px 9px}
      #calibration button{cursor:pointer}
      #calibration button:hover:not(:disabled),#calibration .cal-files label:hover{border-color:#6977c8;background:#f5f6ff}
      #calibration button:disabled{cursor:default;opacity:.6}
      #calibration .cal-steps{display:grid;gap:4px}
      #calibration .cal-steps button{display:flex;align-items:center;justify-content:space-between;border-color:transparent;text-align:left}
      #calibration button[aria-current=step]{background:#eceffe;color:#3949ac;font-weight:600}
      #calibration .cal-steps span{font-size:12px;color:#16725c}
      #calibration fieldset{border:none;display:grid;grid-template-columns:1fr 1fr;gap:8px;padding:0;margin:0;min-width:0}
      #calibration legend{font-size:13px;font-weight:600;margin-bottom:8px}
      #calibration .cal-controls label{min-width:0;font-size:12px;color:#53617c}
      #calibration input[type=number]{margin-top:4px;width:100%;color:#1e2944;border-color:#919eb8}
      #calibration input[readonly]{background:#f4f6fb}
      #calibration .cal-apply{grid-column:1/-1}
      #calibration .cal-export{background:#4e5dc5;color:white;border:none;min-height:40px;margin-top:auto;font-weight:600}
      #calibration .cal-export:hover:not(:disabled){background:#3f4fb0}
      #calibration .cal-error{color:#a0243c}
      @media(max-width:820px){#calibration:not([hidden]){grid-template-columns:minmax(0,1fr) 210px;gap:8px}#calibration .cal-panel{padding:12px}}
      @media(max-height:720px){#calibration .cal-panel{padding:12px}#calibration .cal-controls{gap:9px}#calibration .cal-steps{gap:0}#calibration button,#calibration input[type=number]{min-height:32px}}
      @media(pointer:coarse){#calibration button,#calibration input[type=number]{min-height:48px}}
    </style>
    <div class="cal-panel cal-preview">
      <div class="cal-line"><h2>参考截图</h2><span class="cal-note cal-size">仅在本机处理</span></div>
      <div class="cal-files">
        <label for="cal-choice">选项画面<input type="file" id="cal-choice" accept="image/png"><span class="cal-note">选择含两行选项的 PNG</span></label>
        <label for="cal-hud">操控画面<input type="file" id="cal-hud" accept="image/png"><span class="cal-note">选择可自由移动时的 PNG</span></label>
      </div>
      <div class="cal-surface">
        <div class="cal-empty">
          <svg width="46" height="42" viewBox="0 0 46 42" stroke="currentColor" fill="none" stroke-width="2" aria-hidden="true">
            <rect x="3" y="4" width="40" height="34" rx="6"/><path d="m3 31 11-11 8 8 8-8 13 12"/><circle cx="30" cy="13" r="3"/>
          </svg>
          <strong>选择两张原始截图</strong><span class="cal-note">分辨率和界面缩放需一致，请移开鼠标。</span>
        </div>
        <canvas hidden aria-label="参考图框选预览，也可以输入像素坐标"></canvas>
      </div>
      <div class="cal-note" role="status"></div>
    </div>
    <form class="cal-panel cal-controls" aria-labelledby="cal-title">
      <div class="cal-line"><h2 id="cal-title">标记区域</h2><span class="cal-note cal-count"></span></div>
      <div class="cal-steps"></div>
      <fieldset><legend>像素坐标</legend>
        <button type="submit" class="cal-apply">应用坐标</button>
      </fieldset>
      <button type="button" class="cal-export">导出 layout.json</button>
      <p class="cal-note">将配置文件与两张原图放在同一目录，保留原文件名。</p>
    </form>`;
  const $ = selector => root.querySelector(selector);
  const canvas = $("canvas"), ctx = canvas.getContext("2d"), surface = $(".cal-surface");
  const buttons = steps.map(([title], index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.append((index + 1) + "　" + title, document.createElement("span"));
    button.onclick = () => select(index);
    $(".cal-steps").append(button);
    return button;
  });
  const fields = ["横坐标", "纵坐标", "宽度", "高度"].map((title, i) => {
    const label = document.createElement("label"), field = document.createElement("input");
    field.type = "number";
    field.name = ["x", "y", "width", "height"][i];
    field.id = label.htmlFor = "cal-" + field.name;
    field.min = i < 2 ? 0 : 1;
    field.required = true;
    label.append(title, field);
    $(".cal-apply").before(label);
    return field;
  });
  const refs = [null, null], boxes = Array(5).fill(null);
  let step = 0, start = null;
  const detail = () => step === 2 || step === 3;
  const current = () => refs[step === 4 ? 1 : 0];
  function message(text, error = false) {
    $('[role="status"]').textContent = text;
    $('[role="status"]').classList.toggle("cal-error", error);
  }
  function scale() {
    const ratio = Math.min(surface.clientWidth / canvas.width, surface.clientHeight / canvas.height);
    canvas.style.width = canvas.width * ratio + "px";
    canvas.style.height = canvas.height * ratio + "px";
  }
  new ResizeObserver(scale).observe(surface);

  function paint(draft) {
    if (!current()) return;
    const image = current().image;
    const [x, y, w, h] = detail() ? boxes[0] : [0, 0, image.naturalWidth, image.naturalHeight];
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      scale();
    }
    ctx.drawImage(image, x, y, w, h, 0, 0, w, h);
    for (const i of detail() ? [2, 3] : step === 4 ? [4] : [0, 1]) {
      const rect = i === step && draft ? draft : boxes[i];
      if (!rect) continue;
      ctx.strokeStyle = i === step ? "#ffca58" : "#54f7df";
      ctx.fillStyle = i === step ? "#ffca5826" : "#54f7df1a";
      ctx.lineWidth = Math.max(1, w / 480);
      ctx.fillRect(...rect);
      ctx.strokeRect(...rect);
    }
  }
  function select(index) {
    step = index;
    start = null;
    const ref = current();
    canvas.hidden = !ref;
    $(".cal-empty").hidden = !!ref;
    $(".cal-size").textContent = ref ? ref.image.naturalWidth + " × " + ref.image.naturalHeight + " px" : "仅在本机处理";
    $(".cal-count").textContent = boxes.filter(Boolean).length + " / 5";
    buttons.forEach((button, i) => {
      button.disabled = i > 0 && i < 4 && !boxes[0];
      button.setAttribute("aria-current", i === step ? "step" : "false");
      button.lastChild.textContent = boxes[i] ? "已标记" : "";
    });
    $("legend").textContent = detail() ? "相对第一行的像素坐标" : "原图像素坐标";
    $("fieldset").disabled = !ref;
    fields.forEach((field, i) => {
      field.readOnly = step === 1 && i >= 2;
      field.value = boxes[step]?.[i] ?? (field.readOnly ? boxes[0][i] : "");
    });
    paint();
    message(ref ? steps[step][1] : step === 4 ? "请选择操控画面。" : "请选择选项画面。");
  }
  root.querySelectorAll("input[type=file]").forEach((input, i) => {
    input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      message("正在读取截图…");
      const image = new Image();
      try {
        if (!/^[^/\\:*?"<>|\u0000-\u001f]+\.png$/i.test(file.name)
            || new Uint8Array(await file.slice(0, 8).arrayBuffer()).join() !== "137,80,78,71,13,10,26,10")
          throw new Error("请选择原始 PNG 截图。");
        image.src = URL.createObjectURL(file);
        await image.decode();
        if (input.files[0] !== file) return;
        const other = refs[1 - i];
        if (other && other.name.toLowerCase() === file.name.toLowerCase())
          throw new Error("两张参考图需要不同的文件名。");
        if (other && (image.naturalWidth !== other.image.naturalWidth || image.naturalHeight !== other.image.naturalHeight))
          throw new Error("两张截图尺寸不同，请选择同一分辨率的原图。");
      } catch (error) {
        if (input.files[0] !== file) return;
        input.value = "";
        message(error.name === "Error" ? error.message : "无法读取这张 PNG，请重新选择。", true);
        return;
      } finally {
        if (image.src) URL.revokeObjectURL(image.src);
      }
      refs[i] = {name: file.name, image};
      input.nextElementSibling.textContent = file.name;
      boxes.fill(null, i ? 4 : 0, i ? 5 : 4);
      select(i && refs[0] ? step : i ? 4 : 0);
    };
  });
  function commit(rect) {
    const [x, y, w, h] = rect;
    if (x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > canvas.width || y + h > canvas.height) {
      paint();
      return message("选框需完全位于当前画面内，宽高至少为 1 像素。", true);
    }
    if (step === 1 && y < boxes[0][1] + boxes[0][3]) {
      paint();
      return message("请在第一行下方标记第二行，两行不能重叠。", true);
    }
    if (step === 0) boxes.fill(null, 1, 4);
    boxes[step] = rect;
    const next = boxes.indexOf(null);
    select(next < 0 ? step : next);
    if (next < 0) message("已标记全部区域。请核对选框，再导出配置。");
  }
  $("form").onsubmit = event => {
    event.preventDefault();
    commit(fields.map(field => field.valueAsNumber));
  };
  function point(event) {
    const rect = canvas.getBoundingClientRect();
    return [Math.round(Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)) * canvas.width),
      Math.round(Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height)) * canvas.height)];
  }
  function selection(event) {
    if (step === 1) return [...start, ...boxes[0].slice(2)];
    const [x, y] = point(event);
    return [Math.min(start[0], x), Math.min(start[1], y), Math.abs(x - start[0]), Math.abs(y - start[1])];
  }
  canvas.onpointerdown = event => {
    if (!event.isPrimary || event.button !== 0) return;
    start = point(event);
    canvas.setPointerCapture(event.pointerId);
  };
  canvas.onpointermove = event => {
    if (start && canvas.hasPointerCapture(event.pointerId)) paint(selection(event));
  };
  canvas.onpointerup = event => {
    if (start && canvas.hasPointerCapture(event.pointerId)) commit(selection(event));
  };
  canvas.onlostpointercapture = () => { start = null; paint(); };
  $(".cal-export").onclick = () => {
    const missing = boxes.indexOf(null);
    if (missing >= 0) {
      select(missing);
      buttons[missing].focus();
      return message("请先标记" + steps[missing][0] + "。", true);
    }
    const [first, second, marker, text, hud] = boxes;
    const layout = {choice_image: refs[0].name, hud_image: refs[1].name, rows: [first, second], marker, text, hud};
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(layout, null, 2)], {type: "application/json"}));
    a.download = "layout.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    message("已生成 layout.json。请与两张参考图放在同一目录。");
  };
  select(0);
})();
