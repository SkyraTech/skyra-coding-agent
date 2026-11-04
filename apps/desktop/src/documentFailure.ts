/** Fixed host failure codes only; never display exception/provider/document text. */
const messages:Record<string,string>={
 renderer_version_timeout:'The document renderer did not start within its time limit. No output was confirmed.',
 renderer_version_failed:'The configured document renderer could not be verified. No output was confirmed.',
 renderer_conversion_timeout:'Document conversion exceeded its time limit. No completed output is available.',
 renderer_conversion_failed:'The document renderer could not complete the conversion. No completed output is available.',
 renderer_output_missing:'The renderer finished without a valid output file. No output was confirmed.',
 renderer_process_failed:'The document renderer stopped unexpectedly. No completed output is available.',
 renderer_deadline_exceeded:'The document renderer exceeded the overall time limit. No completed output is available.',
 native_rendering_unavailable:'Native document rendering is unavailable. No completed output is available.',
 permission_changed:'Document access changed while processing. No completed output is available.',
 publication_failed:'The document could not be stored safely. No completed output is available.',
 host_interrupted:'The host stopped before completion was confirmed. This job was not automatically restarted.',
 submission_failed:'The document worker could not start this job. No output was confirmed.'
};
export function documentFailure(value:unknown):string{
 return typeof value==='string'&&Object.hasOwn(messages,value)?messages[value]!:'Document processing failed. No completed output is available.';
}
