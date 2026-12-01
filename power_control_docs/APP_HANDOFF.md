# PUUR app handoff — Shut Down Litter Mat

Add Settings → Shut Down Litter Mat → confirmation dialog.
After confirmation, use Cloud Firestore signed-in user UID to add a document:

Path: `users/{uid}/commands/power/requests/{autoId}`

Flutter/Dart example:

```dart
final user = FirebaseAuth.instance.currentUser;
if (user == null) throw Exception('Please sign in first.');
await FirebaseFirestore.instance
    .collection('users').doc(user.uid)
    .collection('commands').doc('power')
    .collection('requests').add({
  'command': 'shutdown',
  'status': 'pending',
  'created_at': FieldValue.serverTimestamp(),
});
```

The Pi listener changes `status` to `shutting_down` when it accepts a live request.
`simulated` means dry-run testing only; `rejected` or `failed` indicates a problem.
Never interpret `shutting_down` as proof that the operating system has fully powered off.
Show a warning to wait for shutdown to complete before unplugging the Raspberry Pi.
This command requires the Pi to be online and signed in through its fixed configured account.
The full shutdown means the app can't switch the Pi on again; the user must power cycle it.
No changes to the existing app Firebase listeners are required beyond this new Settings action.
