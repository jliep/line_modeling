
(() => {
  const root = document.getElementById('all-model-compute-v1');
  const start = () => {
    if (root.dataset.initialized) return;
    root.dataset.initialized = 'true';
    const dataset = JSON.parse(document.getElementById('amc-data-v1').textContent);
    const controls = Object.fromEntries(Array.from(root.querySelectorAll('[data-control]')).map(el => [el.dataset.control,el]));
    const tooltip = root.querySelector('.amc-tooltip');
    const detail = root.querySelector('.amc-selected');
    const metrics = ['joe_univ','joe_moral','logan_moral'];
    const group = m => m.group === 'historical' ? 'historical' : m.group === 'L0' ? 'L0' : 'L'+m.level;
    const groups = ['L0','L1','L2','L3','L4','L5','L6','L7','historical'];
    const palette = {L0:'var(--foreground)',L1:'var(--viz-series-1)',L2:'var(--viz-series-2)',L3:'var(--viz-series-3)',L4:'var(--viz-series-4)',L5:'var(--viz-series-5)',L6:'var(--viz-series-6)',L7:'color-mix(in srgb,var(--viz-series-1) 45%,var(--viz-series-5))',historical:'var(--muted-foreground)'};
    const freshState = () => ({panel:'all',policy:'map_scaled4',axis:'compute',temperature:'both',hidden:[],selected:null});
    let state = freshState();
    let pinned = false;
    const applyState = saved => {
      const data = saved?.privateContent || saved?.modelContent || saved || {};
      state = {...freshState(),...data};
      if (!['all','dopt','complement'].includes(state.panel)) state.panel='all';
      if (!['horizon1000','map_scaled4'].includes(state.policy)) state.policy='horizon1000';
      if (!['compute','budget'].includes(state.axis)) state.axis='compute';
      if (!['both','cold','warm'].includes(state.temperature)) state.temperature='both';
      if (!Array.isArray(state.hidden)) state.hidden=[];
      state.hidden=state.hidden.filter(g => groups.includes(g));
      if (state.selected && !dataset.models.some(m => m.id===state.selected)) state.selected=null;
      Object.keys(controls).forEach(k => controls[k].value=state[k]);
    };
    applyState(window.openai?.widgetState);
    const save = () => {
      const useful = {panel:state.panel,policy:state.policy,axis:state.axis,temperature:state.temperature,selected:state.selected};
      window.openai?.setWidgetState?.({modelContent:useful,privateContent:state})?.catch?.(() => {});
    };
    const visible = m => !state.hidden.includes(group(m)) && (state.temperature==='both'||m.arm===state.temperature||m.group==='historical');
    const key = () => state.panel+'|'+state.policy;
    const color = m => palette[group(m)];
    const symbol = m => {
      if (m.group==='L0' || /old_L0/.test(m.id)) return d3.symbolSquare;
      if (m.group==='rollout' || /old_realL1/.test(m.id)) return d3.symbolStar;
      if (m.group==='historical') return /fullinfo/.test(m.id) ? d3.symbolCross : d3.symbolDiamond;
      return m.selector==='queue' ? d3.symbolTriangle : m.selector==='full' ? d3.symbolDiamond : d3.symbolCircle;
    };
    const format = x => Number.isFinite(x) ? d3.format('.3f')(x) : '—';
    const seconds = x => Number.isFinite(x) ? d3.format(',.1f')(x)+' s' : 'unavailable';
    const currentRows = () => dataset.models.filter(m => visible(m) && m.views[key()]).map(m => ({...m,v:m.views[key()]}));
    const label = m => m.label || m.id;
    const describe = m => {
      const v=m.views[key()];
      return `${label(m)} · ${seconds(v.runtime)} · ${v.n_runs} runs / ${v.n_maps} maps · ${v.n_unfinished} unfinished runs`;
    };
    function updateDetail() {
      const m=dataset.models.find(m => m.id===state.selected && visible(m) && m.views[key()]);
      const count=currentRows().length;
      detail.textContent=m ? describe(m) : `${count} visible models · 5 complete warm models, 12 cold models and 3 old benchmarks`;
    }
    const legend = d3.select(root.querySelector('.amc-levels'));
    legend.selectAll('button').data(groups).join('button')
      .attr('type','button').attr('class','amc-level cursor-interaction')
      .attr('aria-pressed',g => !state.hidden.includes(g))
      .on('click',(_,g) => { state.hidden=state.hidden.includes(g) ? state.hidden.filter(x=>x!==g) : [...state.hidden,g]; pinned=false;tooltip.hidden=true;drawAll(true);save(); })
      .each(function(g) { const b=d3.select(this);b.append('span').attr('class','amc-swatch').style('background',palette[g]);b.append('span').text(g==='historical'?'Old benchmarks':g==='L0'?'L0':g+' reasoning'); });
    const charts = Array.from(root.querySelectorAll('.amc-panel')).map((el,i) => {
      const svg=d3.select(el.querySelector('svg'));
      svg.append('desc').text('Every retained model appears. Colour denotes reasoning level and shape denotes prediction selector or rollout. Grey hollow markers are historical benchmarks.');
      const frame=svg.append('rect').attr('data-chart-frame','').attr('fill','none').attr('stroke','var(--border)');
      const gx=svg.append('g').attr('class','amc-x-axis');
      const gy=svg.append('g').attr('class','amc-y-axis');
      const xlabel=svg.append('text').attr('class','axis-title').attr('data-axis','x').attr('text-anchor','middle');
      const ylabel=svg.append('text').attr('class','axis-title').attr('data-axis','y').attr('text-anchor','middle');
      const refs=svg.append('g').attr('class','amc-reference-lines');
      const intervals=svg.append('g').attr('class','amc-intervals');
      const marks=svg.append('g').attr('class','amc-marks');
      const guide=svg.append('line').attr('data-chart-hover-guide','').attr('stroke','var(--muted-foreground)').attr('stroke-width',.7).attr('opacity',0);
      const hover=svg.append('path').attr('data-chart-hover-marker','').attr('fill','none').attr('stroke-width',1.5).attr('opacity',0);
      const overlay=svg.append('rect').attr('fill','transparent').attr('data-chart-hit','').attr('data-chart-hover-overlay','nearest-point').attr('class','cursor-interaction');
      return {el,svg,frame,gx,gy,xlabel,ylabel,refs,intervals,marks,guide,hover,overlay,metric:metrics[i],first:true,positions:[]};
    });
    function showTip(chart,p,clientX,clientY) {
      if (!p) return;
      const m=p.model,v=m.views[key()],met=v.metrics[chart.metric];
      tooltip.replaceChildren();
      const title=document.createElement('div');title.dataset.tipName='';title.textContent=label(m);tooltip.appendChild(title);
      const val=document.createElement('div');val.dataset.tipValue='';val.className='tabular-nums';val.textContent=`${chart.metric==='joe_univ'?'r':'ΔR²'} ${format(met.estimate)} · 95% [${format(met.ci_lo)}, ${format(met.ci_hi)}]`;tooltip.appendChild(val);
      const timing=document.createElement('div');timing.className='tabular-nums';timing.textContent=`${seconds(v.runtime)} · ${v.n_runs} runs · ${v.n_unfinished} unfinished`;tooltip.appendChild(timing);
      const n=document.createElement('div');n.textContent=`${m.runs_per_map} runs/map${m.group==='historical'?' · historical timing':''}`;tooltip.appendChild(n);
      if (chart.metric!=='joe_univ' && Number.isFinite(met.beta_U_AW)) {
        const beta=document.createElement('div');beta.className='tabular-nums';beta.textContent=`U coefficient β ${format(met.beta_U_AW)}`;tooltip.appendChild(beta);
      }
      tooltip.hidden=false;
      const rr=root.getBoundingClientRect(),tr=tooltip.getBoundingClientRect();
      const left=Math.max(4,Math.min(rr.width-tr.width-4,clientX-rr.left+12));
      const top=Math.max(4,Math.min(root.scrollHeight-tr.height-4,clientY-rr.top+14));
      tooltip.style.left=left+'px';tooltip.style.top=top+'px';
      chart.hover.attr('d',d3.symbol(symbol(m),m.group==='rollout'?120:100)()).attr('transform',`translate(${p.x},${p.y})`).attr('stroke',color(m)).attr('opacity',1);
    }
    function pointAt(chart,event) {
      const [px,py]=d3.pointer(event,chart.svg.node());
      const positions=chart.positions;
      if (!positions.length) return null;
      let nearest=null,best=Infinity;
      for (const p of positions) { const dd=(p.x-px)**2+(p.y-py)**2;if(dd<best){best=dd;nearest=p;} }
      const radius=window.matchMedia('(pointer:coarse)').matches?35:25;
      return best<=radius**2 ? nearest : null;
    }
    function draw(chart,animate) {
      const width=Math.max(260,chart.el.clientWidth),height=340;
      const margin={left:64,right:13,top:14,bottom:66};
      const left=margin.left,right=width-margin.right,top=margin.top,bottom=height-margin.bottom;
      chart.svg.attr('viewBox',`0 0 ${width} ${height}`).attr('height',height);
      chart.frame.attr('x',left).attr('y',top).attr('width',right-left).attr('height',bottom-top);
      const rows=currentRows(), points=rows.filter(m=>state.axis==='compute'||m.group!=='historical');
      const vals=rows.flatMap(m=>{const a=m.v.metrics[chart.metric];return[a.estimate,a.ci_lo,a.ci_hi];}).filter(Number.isFinite);
      let [ylo,yhi]=vals.length?d3.extent(vals):[0,1];
      const span=Math.max(chart.metric==='joe_univ'?.1:.02,yhi-ylo);ylo-=span*.12;yhi+=span*.12;
      const y=d3.scaleLinear().domain([ylo,yhi]).range([bottom-7,top+7]);
      let x;
      if (state.axis==='compute') {
        let [xlo,xhi]=d3.extent(points.map(m=>m.v.runtime).filter(v=>v>0));
        if (!Number.isFinite(xlo)) [xlo,xhi]=[1,10];
        const delta=Math.max(.15,Math.log(xhi/xlo));
        x=d3.scaleLog().domain([xlo*Math.exp(-.07*delta),xhi*Math.exp(.07*delta)]).range([left+8,right-8]);
      } else {
        let [xlo,xhi]=d3.extent(points.map(m=>m.budget).filter(Number.isFinite));if(!Number.isFinite(xlo))[xlo,xhi]=[0,7];
        const pad=Math.max(.4,(xhi-xlo)*.06);x=d3.scaleLinear().domain([xlo-pad,xhi+pad]).range([left+8,right-8]);
      }
      const reduced=window.matchMedia('(prefers-reduced-motion:reduce)').matches;
      const duration=animate&&!chart.first&&!reduced?200:0;
      chart.gx.attr('transform',`translate(0,${bottom})`).call(state.axis==='compute'?d3.axisBottom(x).ticks(width<400?3:4,'~s'):d3.axisBottom(x).tickValues((width<400?[0,2,4,7]:d3.range(8)).filter(v=>v>=x.domain()[0]&&v<=x.domain()[1])).tickFormat(d3.format('d')));
      chart.gy.attr('transform',`translate(${left},0)`).call(d3.axisLeft(y).ticks(5).tickFormat(chart.metric==='joe_univ'?d3.format('.1f'):d3.format('.2f')));
      chart.xlabel.attr('x',(left+right)/2).attr('y',height-15).text(state.axis==='compute'?'Mean execution seconds (log scale)':'Prediction budget');
      chart.ylabel.attr('transform',`translate(16,${(top+bottom)/2}) rotate(-90)`).text(chart.metric==='joe_univ'?'Pearson r':'Incremental OLS R²');
      const refs=state.axis==='budget'?rows.filter(m=>m.group==='historical'):[];
      chart.refs.selectAll('line').data(refs,m=>m.id).join('line').attr('data-model-id',m=>m.id).attr('x1',left+8).attr('x2',right-8).attr('y1',m=>y(m.v.metrics[chart.metric].estimate)).attr('y2',m=>y(m.v.metrics[chart.metric].estimate)).attr('stroke','var(--muted-foreground)').attr('opacity',m=>m.id===state.selected?.9:.45).attr('stroke-width',m=>m.id===state.selected?1.5:.7).attr('stroke-dasharray','3 3');
      const intervals=chart.intervals.selectAll('line').data(points,m=>m.id).join('line').attr('stroke',m=>color(m)).attr('stroke-width',m=>m.id===state.selected?1.6:.8).attr('opacity',m=>m.id===state.selected?.9:.20);
      (duration?intervals.transition().duration(duration):intervals).attr('x1',m=>x(state.axis==='compute'?m.v.runtime:m.budget)).attr('x2',m=>x(state.axis==='compute'?m.v.runtime:m.budget)).attr('y1',m=>y(m.v.metrics[chart.metric].ci_lo)).attr('y2',m=>y(m.v.metrics[chart.metric].ci_hi));
      const anchors=chart.marks.selectAll('a').data(points,m=>m.id).join(enter=>{const a=enter.append('a').attr('href','#amc-selected-model');a.append('path');return a;}).attr('data-model-id',m=>m.id)
        .attr('aria-label',m=>`${describe(m)}; ${chart.metric==='joe_univ'?'correlation':'incremental R squared'} ${format(m.v.metrics[chart.metric].estimate)}`)
        .on('click',(event,m)=>{event.preventDefault();state.selected=m.id;pinned=true;updateDetail();drawAll(false);save();})
        .on('focus',(_,m)=>{const v=m.v;detail.textContent=describe(m)+` · ${chart.metric==='joe_univ'?'r':'ΔR²'} ${format(v.metrics[chart.metric].estimate)}`;});
      (duration?anchors.transition().duration(duration):anchors).attr('transform',m=>`translate(${x(state.axis==='compute'?m.v.runtime:m.budget)},${y(m.v.metrics[chart.metric].estimate)})`);
      anchors.select('path').attr('d',m=>d3.symbol(symbol(m),m.group==='rollout'?85:m.group==='historical'?70:38)())
        .attr('fill',m=>m.arm==='warm'?color(m):'none').attr('fill-opacity',m=>m.id===state.selected?1:.78)
        .attr('stroke',m=>m.id===state.selected?'var(--foreground)':color(m))
        .attr('stroke-width',m=>m.id===state.selected?1.6:1.2);
      chart.positions=points.map(m=>({model:m,x:x(state.axis==='compute'?m.v.runtime:m.budget),y:y(m.v.metrics[chart.metric].estimate)}));
      chart.overlay.attr('x',left).attr('y',top).attr('width',right-left).attr('height',bottom-top)
        .on('pointermove',event=>{if(pinned)return;const[px]=d3.pointer(event,chart.svg.node());chart.guide.attr('x1',px).attr('x2',px).attr('y1',top).attr('y2',bottom).attr('opacity',.3);const p=pointAt(chart,event);if(p)showTip(chart,p,event.clientX,event.clientY);else{tooltip.hidden=true;chart.hover.attr('opacity',0);}})
        .on('pointerleave',()=>{if(!pinned){tooltip.hidden=true;chart.hover.attr('opacity',0);chart.guide.attr('opacity',0);}})
        .on('click',event=>{const p=pointAt(chart,event);if(p){pinned=true;state.selected=p.model.id;updateDetail();drawAll(false);showTip(chart,p,event.clientX,event.clientY);save();}else{pinned=false;tooltip.hidden=true;charts.forEach(c=>c.hover.attr('opacity',0));}});
      const tickNodes=chart.gx.selectAll('.tick text').nodes();
      if (tickNodes.length>1) {
        const a=tickNodes[0].getBBox(),b=tickNodes[tickNodes.length-1].getBBox();
        if(a.width>40)d3.select(tickNodes[0]).attr('text-anchor','start');
        if(b.width>40)d3.select(tickNodes[tickNodes.length-1]).attr('text-anchor','end');
      }
      chart.first=false;
    }
    function drawAll(animate=false) {
      legend.selectAll('button').attr('aria-pressed',g=>!state.hidden.includes(g));
      charts.forEach(c=>draw(c,animate));updateDetail();
    }
    Object.entries(controls).forEach(([k,el])=>el.addEventListener('change',()=>{state[k]=el.value;pinned=false;tooltip.hidden=true;drawAll(true);save();}));
    window.addEventListener('openai:set_globals',event=>{if(event.detail?.globals?.widgetState){applyState(event.detail.globals.widgetState);drawAll(false);}});
    const resize=new ResizeObserver(()=>{pinned=false;tooltip.hidden=true;drawAll(false);});charts.forEach(c=>resize.observe(c.el));
    drawAll(false);
    root.dataset.modelCount=dataset.models.length;
  };
  if (window.d3) start();
  else document.getElementById('amc-d3-v1').addEventListener('load',start,{once:true});
})();
