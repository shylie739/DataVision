// The server acknowledges every block before the next slice is read.
export default function ({parentElement, data, setTriggerValue}) {
  const find = q => parentElement.querySelector(q);
  const zone = find('section'), input = find('input'), pick = find('#pick');
  const status = find('#status'), clear = find('#clear'), bar = find('progress');
  const owner = parentElement.host || parentElement;
  const bytes = n => n < 1024 ? n+' B' : n < 1048576 ? (n/1024).toFixed(1)+' KB' : (n/1048576).toFixed(1)+' MB';
  const show = (name, text, busy, percent=0) => {
    find('b').textContent = name || '或将文件拖到这里';
    status.textContent = text;
    bar.hidden = !busy;
    bar.value = percent;
    pick.disabled = busy;
    clear.hidden = !name && !busy;
    clear.textContent = busy ? '取消' : '移除';
  };
  function cancel() {
    owner.currentUpload = null;
    input.value = '';
    show('', '支持所有文件类型', false);
    setTriggerValue('packet', {clear:true});
  }
  function send(job, offset) {
    if (offset === job.sent) return;
    job.sent = offset;
    const file = job.file;
    show(file.name, '正在上传 '+bytes(offset)+' / '+bytes(file.size),true,offset/(file.size||1));
    const reader = new FileReader();
    reader.onload = () => {
      if (owner.currentUpload !== job) return;
      setTriggerValue('packet',{id:job.id,name:file.name,size:file.size,offset,
        content:reader.result.split(',')[1]});
    };
    reader.onerror = () => {cancel();status.textContent='无法读取文件，请重新选择。'};
    reader.readAsDataURL(file.slice(offset,offset+data.chunk));
  }
  function start(file) {
    if (!file || pick.disabled) return;
    const job={file,id:crypto.randomUUID(),sent:-1};
    owner.currentUpload=job;
    send(job,0);
  }
  pick.onclick=()=>input.click();
  input.onchange=()=>{start(input.files[0]);input.value=''};
  clear.onclick=cancel;
  zone.ondragover=e=>{e.preventDefault();zone.classList.add('over')};
  zone.ondragleave=()=>zone.classList.remove('over');
  zone.ondrop=e=>{
    e.preventDefault();zone.classList.remove('over');
    if(e.dataTransfer.files.length===1) start(e.dataTransfer.files[0]);
    else if (!pick.disabled) status.textContent='请一次选择一个文件。';
  };
  const job=owner.currentUpload;
  if (data.done) {
    owner.currentUpload=null;
    show(data.name,'已上传 · '+bytes(data.size),false);
  } else if(data.error) {
    owner.currentUpload=null;
    show('',data.error,false);
  } else if(job && data.uid===job.id) {
    send(job,data.offset);
  } else if(data.uid) {
    show(data.name,'连接已中断，请移除并重新上传。',false);
  } else if(!job) show('', '支持所有文件类型 · 分块传输',false);
}
