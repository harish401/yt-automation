# Google Cloud and YouTube OAuth

## Create the Desktop OAuth client

1. In Google Cloud Console, create/select a project and enable **YouTube Data API v3**.
2. Configure the OAuth consent screen/audience. If the account is external and the app is in **Testing**, add the channel's Google account as a test user.
3. Create an OAuth client of type **Desktop app**. Download the JSON file.
4. Put it at `secrets/client_secret.json` (or update `GOOGLE_CLIENT_SECRETS_FILE` in `.env`) and restrict the local file to your user:

   ```bash
   chmod 600 secrets/client_secret.json
   ```

5. Install optional OAuth dependencies in the project venv and authorize in the browser:

   ```bash
   .venv/bin/python -m pip install -e '.[youtube]'
   .venv/bin/python -m mysterymind authorize
   ```

The flow requests `https://www.googleapis.com/auth/youtube`. The broader scope is required for the pre-upload channel identity check (`channels.list`); the uploader refuses to proceed when the token resolves to a different channel. The refresh token is written to the configured profile token path with mode `0600`. Do not paste either file or any token into chat or commit it.

### Multiple channels

Use one client/token/profile pair per channel. The English and Tamil examples are in `config/channels/english.env.example` and `config/channels/tamil.env.example`. For each profile, authorize with its own client JSON, save to its own token path, run `mysterymind channel-info`, and copy the returned `channel_id` into `YOUTUBE_CHANNEL_ID`. Never share one token between the English and Tamil workers.

## Token lifetime and production scheduling

Google's OAuth documentation says refresh tokens for an external app in Testing expire after seven days when the requested scope is outside basic profile/email scopes. That is too short for unattended daily scheduling. For sustained automation, review the OAuth consent app status and move it to the appropriate production/personal mode before enabling the scheduler. Complete any Google verification process the Console requires for your project and scope. This setup has not been performed for you.

Tokens can still be revoked or expire. If authorization stops working, the pipeline fails closed and alerts; rerun `mysterymind authorize` locally. Never put a token in n8n or the workflow JSON.

## First private test upload

1. Generate a full dry-run and verify the final video and `quality.json` report.
2. Confirm `YOUTUBE_UPLOAD_ENABLED=true` in `.env`.
3. In YouTube Studio, verify the Google account/channel you selected in the Desktop OAuth browser flow.
4. Confirm the configured profile resolves to the intended account with `.venv/bin/python -m mysterymind channel-info` before any upload.
5. Run the command below with the job ID. It shows a Terms/copyright notice and asks for interactive certification before sending any request:

   ```bash
   .venv/bin/python -m mysterymind upload --job-id JOB_ID --privacy-status private --confirm
   ```

The dashboard has the same per-video privacy selection. Public/unlisted manual uploads still require a passed quality report, OAuth, the dashboard token, and the certification phrase. Initial tests should use `private`.

## Enable automatic scheduled publishing

1. Keep `YOUTUBE_UPLOAD_ENABLED=false` through setup and dry-run tests.
2. After the private test, set `YOUTUBE_UPLOAD_ENABLED=true` in the local `.env` and restart the dashboard process.
3. Open the dashboard on localhost, enter the authorized YouTube channel name or handle, set the daily time in Asia/Kolkata, select **Enable automatic scheduled publishing**, and enter `CONFIRM AUTOMATIC SCHEDULING`.
4. Only activate the n8n schedule after the dashboard shows scheduling enabled and the selected account/channel is correct.

For every daily release the app sends `privacyStatus=private` and a future ISO 8601 `publishAt` time. YouTube's API permits `publishAt` only for a private video that has never been published; the app calculates the next configured time and avoids past times. The app never changes an existing video's visibility.

## Quota and recovery

The default local guard is `YOUTUBE_DAILY_UPLOAD_LIMIT=100`, matching the current documented `videos.insert` daily bucket. Set it lower if the Cloud Console shows a smaller project limit. Google quota resets at midnight Pacific Time. The app reserves one local count before starting a new resumable session; retries to that session do not count as another insert attempt. Thumbnail set requests are also tracked by Google's general quota bucket, but there is no API used here to read live project quota.

If a process stops during upload, retry the job. The session URI and acknowledged byte offset are stored locally. If Google reports a missing/expired session and the upload result is ambiguous, the app does not create another session automatically. Check the channel's YouTube Studio uploads before deciding what to do.

## Policy note

The dashboard and CLI present a YouTube Terms/copyright certification before manual upload. The automatic schedule switch requires an explicit local confirmation, and the scheduled video remains private until its configured publication time. Read current YouTube API terms and policies before enabling uploads for a channel.
