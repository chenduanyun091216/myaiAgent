function initApiWorkbench(){
 const toolsView=$('view-tools');
 if(!toolsView||toolsView.dataset.workbenchReady)return;
 window.initSwaggerApiDocs(toolsView);
 toolsView.dataset.workbenchReady='1';
}
