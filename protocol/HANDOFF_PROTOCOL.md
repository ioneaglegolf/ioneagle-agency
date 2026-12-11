# Simulation handoff protocol
- Each agent writes ONLY to sim-CMP-002/outputs/<agent-slug>/.
- Each agent ends its output with a fenced ```json block named HANDOFF containing: task_id, from, to, status (state-machine value), artifacts (paths), register_updates (list of {register,row_id,field,old,new,evidence}), approval_requests, blockers.
- Marketing Operations is the only agent that writes sim-CMP-002/SIM_TASK_REGISTER.csv, SIM_APPROVAL_QUEUE.csv and SIM_WORKFLOW_LOG.csv.
- No agent edits Google Drive. No agent calls ad, social, email, website, FTP or media-generation tools.
