import 'package:eafs_core/eafs_core.dart';
import 'package:flutter/material.dart';

class ComingSoonPage extends StatelessWidget {
  const ComingSoonPage({super.key, required this.module, required this.icon});
  final String module;
  final IconData icon;

  @override
  Widget build(BuildContext context) {
    return EmptyState(
        icon: icon,
        title: '$module is coming next',
        message: 'This module is being rebuilt in the new design and will appear here in an upcoming update.');
  }
}
