import { useState } from 'react';

export default function AssessmentEditor() {
  const [stage, setStage] = useState('online_assessment');

  return (
    <form>
      <label htmlFor="assessment-stage">Stage</label>
      <select id="assessment-stage" value={stage} onChange={(event) => setStage(event.target.value)}>
        <option value="online_assessment">Online assessment</option>
        <option value="coding_assessment">Coding assessment</option>
        <option value="voice_interview">Voice interview</option>
      </select>

      <button type="button">Send invite</button>
    </form>
  );
}
