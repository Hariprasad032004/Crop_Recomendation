/* Local SVG charts: no CDN dependencies, real evaluation data, vector exports. */
(() => {
  const status = document.getElementById('trainingStatus');
  if (status.dataset.state === 'running') {
    const poll = async () => {
      try {
        const response = await fetch('/comparison/status');
        if (!response.ok) throw new Error('status unavailable');
        const job = await response.json();
        status.textContent = job.message;
        status.dataset.state = job.state;
        if (job.state === 'complete') { location.reload(); return; }
        if (job.state !== 'running') { document.getElementById('trainComparison').disabled = false; return; }
      } catch (_) { status.textContent = 'Unable to check training status. Refresh this page to reconnect.'; }
      setTimeout(poll, 3000);
    };
    setTimeout(poll, 1500);
  }
  const dataEl = document.getElementById('comparisonData');
  if (!dataEl) return;
  const data = JSON.parse(dataEl.textContent);
  const palette = ['#28634b', '#407ec9', '#927127', '#8362b6', '#b2463d'];
  const ns = 'http://www.w3.org/2000/svg';
  function node(tag, attrs = {}, text) {
    const el = document.createElementNS(ns, tag);
    Object.entries(attrs).forEach(([key, val]) => el.setAttribute(key, val));
    if (text !== undefined) el.textContent = text;
    return el;
  }
  function add(parent, tag, attrs, text) { const el = node(tag, attrs, text); parent.appendChild(el); return el; }
  function label(svg, x, y, text, attrs = {}) {
    return add(svg, 'text', {x, y, fill:'#52665a','font-size':12,'font-family':'Arial, sans-serif',...attrs}, text);
  }
  function canvas(id, width, height, title) {
    const container = document.getElementById(id); container.replaceChildren();
    const svg = add(container, 'svg', {xmlns:ns,viewBox:`0 0 ${width} ${height}`,role:'img','aria-label':title});
    add(svg,'title',{},title);
    add(svg,'rect',{width,height,fill:'#fffef9'});
    return svg;
  }
  function tooltip(el, text) { add(el,'title',{},text); }
  function grid(svg, plot, maximum, unit = '') {
    for (let i=0;i<=5;i++) {
      const value = maximum*i/5, y = plot.y+plot.h*(1-i/5);
      add(svg,'line',{x1:plot.x,x2:plot.x+plot.w,y1:y,y2:y,stroke:'#e3ebe6','stroke-width':1});
      label(svg,plot.x-12,y+4,Math.round(value).toLocaleString('en-IN')+unit,{'text-anchor':'end'});
    }
  }
  function bars(id, rows, fields, title, percentage = true, units = 'INR/quintal') {
    const svg = canvas(id,900,350,title), plot = {x:72,y:24,w:800,h:260};
    const peak = Math.max(...rows.flatMap(row=>fields.map(f=>row[f.key])));
    const maximum = percentage ? 100 : Math.max(1,Math.ceil(peak/100)*100);
    grid(svg,plot,maximum,percentage?'%':'');
    const group = plot.w/rows.length, barWidth = Math.min(45,group/(fields.length+2));
    rows.forEach((row,i)=>{
      fields.forEach((f,j)=>{
        const value=row[f.key], h=plot.h*value/maximum;
        const x=plot.x+group*(i+.5)-fields.length*barWidth/2+j*barWidth;
        const bar=add(svg,'rect',{x:x+3,y:plot.y+plot.h-h,width:barWidth-6,height:h,rx:3,fill:palette[j]});
        tooltip(bar,`${row.name} · ${f.label}: ${value.toFixed(2)}${percentage?'%':' '+units}`);
        label(svg,x+barWidth/2,plot.y+plot.h-h-8,value.toFixed(1),{'text-anchor':'middle','font-size':11,fill:palette[j]});
      });
      label(svg,plot.x+group*(i+.5),plot.y+plot.h+30,row.name,{'text-anchor':'middle','font-size':14});
    });
  }
  bars('modelComparison',data.crop.models,[{key:'accuracy_pct',label:'Accuracy'},{key:'precision_pct',label:'Macro precision'},{key:'recall_pct',label:'Macro recall'},{key:'f1_pct',label:'Macro F1'}],`Test classification scores in ${data.crop.test_year}`);
  function validation() {
    const svg=canvas('validationChart',900,330,'Chronological validation accuracy by year');
    const p={x:72,y:24,w:760,h:240}; grid(svg,p,100,'%');
    const years=data.crop.validation_years;
    const x=i=>p.x+40+i*(p.w-80)/(years.length-1);
    years.forEach((year,i)=>label(svg,x(i),p.y+p.h+30,String(year),{'text-anchor':'middle'}));
    data.crop.models.forEach((model,index)=>{
      const points=model.folds.map((fold,i)=>[x(i),p.y+p.h*(1-fold.accuracy_pct/100)]);
      add(svg,'polyline',{points:points.map(p=>p.join(',')).join(' '),fill:'none',stroke:palette[index],'stroke-width':2.5});
      points.forEach((point,i)=>{
        const circle=add(svg,'circle',{cx:point[0],cy:point[1],r:5,fill:palette[index],stroke:'white','stroke-width':1.5});
        tooltip(circle,`${model.name} · ${years[i]}: ${model.folds[i].accuracy_pct.toFixed(2)}%`);
      });
    });
  }
  validation();
  function diagnostics() {
    const name=document.getElementById('diagnosticModel').value;
    const model=data.crop.models.find(m=>m.name===name);
    if (model.districts && document.getElementById('districtChart')) {
      const rows=[...model.districts].sort((a,b)=>a.train_rows-b.train_rows || a.district.localeCompare(b.district));
      const districtSvg=canvas('districtChart',850,rows.length*25+56,name+' · district test accuracy');
      ['District','Training rows','Test accuracy · '+name,'Correct / tested'].forEach((title,i)=>
        label(districtSvg,[10,158,290,730][i],21,title,{'font-weight':'bold'}));
      rows.forEach((row,i)=>{
        const y=50+i*25;
        label(districtSvg,10,y,row.district);
        label(districtSvg,210,y,row.train_rows,{'text-anchor':'middle'});
        if (!row.test_rows) {label(districtSvg,290,y,'No test records'); return;}
        add(districtSvg,'rect',{x:290,y:y-12,width:365,height:14,rx:3,fill:'#edf1e9'});
        const bar=add(districtSvg,'rect',{x:290,y:y-12,width:3.65*row.accuracy_pct,height:14,rx:3,fill:'#28634b'});
        tooltip(bar,row.district+' · '+name+' · '+row.accuracy_pct.toFixed(2)+'%');
        label(districtSvg,666,y,row.accuracy_pct.toFixed(1)+'%');
        label(districtSvg,765,y,row.correct+' / '+row.test_rows,{'text-anchor':'middle'});
      });
    }
    const crops=[...model.per_crop].sort((a,b)=>a.f1_pct-b.f1_pct||a.crop.localeCompare(b.crop));
    const width=600,height=crops.length*27+55;
    const svg=canvas('cropF1',width,height,`${name}: test macro F1 per crop`);
    [0,20,40,60,80,100].forEach(v=>{
      const x=145+v*3.7;
      add(svg,'line',{x1:x,x2:x,y1:24,y2:height-22,stroke:'#e4ece7'});
      label(svg,x,15,v+'%',{'text-anchor':'middle','font-size':10});
    });
    crops.forEach((crop,i)=>{
      const y=30+i*27;
      label(svg,132,y+14,crop.crop,{'text-anchor':'end','font-size':12});
      const bar=add(svg,'rect',{x:145,y,width:crop.f1_pct*3.7,height:18,rx:3,fill:'#28634b'});
      tooltip(bar,`${crop.crop}: F1 ${crop.f1_pct.toFixed(2)}%, ${crop.support} test rows`);
      label(svg,150+crop.f1_pct*3.7,y+14,crop.f1_pct.toFixed(1),{'font-size':11});
    });
    const labels=data.crop.labels,cell=24,offset=125,size=offset+cell*labels.length+30;
    const matrix=canvas('confusionChart',size,size+55,`${name}: confusion matrix, actual rows and predicted columns`);
    labels.forEach((name,i)=>{
      label(matrix,offset-8,offset+i*cell+16,name,{'text-anchor':'end','font-size':10});
      label(matrix,offset+i*cell+13,offset-10,name,{transform:`rotate(-55 ${offset+i*cell+13} ${offset-10})`,'text-anchor':'start','font-size':10});
      const total=model.confusion[i].reduce((a,b)=>a+b,0);
      model.confusion[i].forEach((count,j)=>{
        const share=total?count/total:0;
        const colour=`rgb(${Math.round(242-215*share)},${Math.round(247-139*share)},${Math.round(244-161*share)})`;
        const rect=add(matrix,'rect',{x:offset+j*cell,y:offset+i*cell,width:cell-1,height:cell-1,fill:colour});
        tooltip(rect,`Actual ${name} → predicted ${labels[j]}: ${count}/${total} (${(share*100).toFixed(1)}%)`);
        if(count)label(matrix,offset+j*cell+11,offset+i*cell+15,String(count),{'text-anchor':'middle','font-size':9,fill:share>.5?'white':'#264e3a','pointer-events':'none'});
      });
    });
    label(matrix,offset+cell*labels.length/2,size+15,'Predicted crop →',{'text-anchor':'middle'});
    label(matrix,15,offset+cell*labels.length/2,'Actual crop →',{transform:`rotate(-90 15 ${offset+cell*labels.length/2})`,'text-anchor':'middle'});
  }
  document.getElementById('diagnosticModel').addEventListener('change',diagnostics); diagnostics();
  if(data.dataset_audit) {
    const audit=data.dataset_audit;
    bars('auditChart',[{name:'Retained',count:audit.cleaned_rows},{name:'Duplicates removed',count:audit.duplicates_removed},
      {name:'Needs review',count:audit.quarantined_rows}],[{key:'count',label:'Records'}],'Dataset record disposition',false,'records');
  }
  if(data.live_checks?.daily_checks.length) {
    const rows=data.live_checks.daily_checks.slice(0,12),h=rows.length*43+75;
    const svg=canvas('apiPriceChart',980,h,'API prices versus original-model seasonal scenarios in INR/quintal');
    const p={x:255,y:28,w:670,h:h-65};
    const max=Math.max(...rows.flatMap(row=>[row.observed_price,row.model_high]))*1.08||1;
    for(let i=0;i<=5;i++) {
      const x=p.x+p.w*i/5;
      add(svg,'line',{x1:x,x2:x,y1:20,y2:h-25,stroke:'#e3ebe6'});
      label(svg,x,h-6,Math.round(max*i/5).toLocaleString('en-IN'),{'text-anchor':'middle','font-size':11});
    }
    rows.forEach((row,i)=>{
      const y=p.y+i*43+12;
      label(svg,p.x-14,y+4,`${row.crop} / ${row.district}`,{'text-anchor':'end'});
      const x=v=>p.x+p.w*v/max;
      const range=add(svg,'line',{x1:x(row.model_low),x2:x(row.model_high),y1:y,y2:y,stroke:'#927127','stroke-width':7,'stroke-linecap':'round'});
      tooltip(range,`Original model across seasons: ₹${row.model_low.toFixed(2)}–₹${row.model_high.toFixed(2)}/quintal`);
      const actual=add(svg,'circle',{cx:x(row.observed_price),cy:y,r:6,fill:'#28634b',stroke:'white','stroke-width':1.5});
      tooltip(actual,`API reported ₹${row.observed_price.toFixed(2)}/quintal · ${row.variety} · ${row.price_date}`);
    });
  }
  if(data.market.state==='ready') {
    const report=data.market.report;
    bars('marketErrors',[{name:'Random Forest',...report.test_rf},{name:'Last-month baseline',...report.test_baseline}],
      [{key:'mae_inr_quintal',label:'MAE'},{key:'rmse_inr_quintal',label:'RMSE'}],'Held-out price forecast errors in INR/quintal',false);
    const rows=data.market.predictions,svg=canvas('priceScatter',620,440,'Actual versus predicted held-out prices in INR/quintal');
    const p={x:85,y:25,w:490,h:340};
    const max=Math.ceil(Math.max(...rows.flatMap(r=>[r.target,r.prediction]))/1000)*1000||1;
    grid(svg,p,max);
    for(let i=0;i<=5;i++) label(svg,p.x+p.w*i/5,p.y+p.h+24,Math.round(max*i/5).toLocaleString('en-IN'),{'text-anchor':'middle','font-size':11});
    add(svg,'line',{x1:p.x,y1:p.y+p.h,x2:p.x+p.w,y2:p.y,stroke:'#819a8b','stroke-dasharray':'6 5'});
    rows.forEach(row=>{
      const dot=add(svg,'circle',{cx:p.x+p.w*row.target/max,cy:p.y+p.h*(1-row.prediction/max),r:4,fill:'#407ec9',opacity:.65});
      tooltip(dot,`${row.crop}, ${row.district}, ${row.period} · actual ₹${row.target.toFixed(2)}, predicted ₹${row.prediction.toFixed(2)}`);
    });
    label(svg,p.x+p.w/2,425,'Actual price (₹/quintal)',{'text-anchor':'middle'});
    label(svg,18,p.y+p.h/2,'Predicted price (₹/quintal)',{transform:`rotate(-90 18 ${p.y+p.h/2})`,'text-anchor':'middle'});
  }
  document.querySelectorAll('[data-chart]').forEach(button=>button.addEventListener('click',()=>{
    const svg=document.querySelector(`#${button.dataset.chart} svg`);
    const url=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml;charset=utf-8'}));
    const link=document.createElement('a');link.href=url;link.download=`${button.dataset.chart}-${data.run_id}.svg`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }));
})();
